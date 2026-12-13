"""작업꾼 쪽 에이전트 흐름: Hermes가 도는 동안 그 세션의 새 메시지를 읽어 서버에 올린다. 서버 쪽은 `yomori/trace.py`.

Hermes는 프로필의 `state.db`(`<HERMES_HOME>/profiles/<프로필>/state.db`, 기본 프로필은 `<HERMES_HOME>/state.db`)의
`messages`에 메시지를 한 건씩 바로 쓴다. 모델이 도구 호출을 내면 도구를 돌리기 전에, 도구 결과는 받자마자다.
`sessions`의 토큰과 API 호출 수도 API 호출마다 는다(2026-12-13, Hermes a428f5344f로 확인).

- 이 작업의 세션만 고른다: 작업꾼이 Hermes를 부르는 폴더는 부를 때마다 새로 만든 임시 폴더이고, Hermes는 그
  폴더를 세션의 `cwd`로 남긴다. 그 `cwd`의 세션만 읽는다. 같은 프로필을 쓰는 다른 일의 세션은 읽지 않는다.
- 읽기만 한다(`mode=ro`). 한 번 읽을 때 세션과 메시지를 한 트랜잭션에서 읽는다.
- 올리는 것: 에이전트의 말(도구 호출과 함께 낸 글), 도구 호출(이름과 인자), 도구 결과, 마지막 답(도구 호출이
  없는 글). Hermes의 사용자 메시지(지시문은 작업꾼이 따로 올린다), 시스템 프롬프트, 추론 요약은 올리지 않는다.
- 토큰: 메시지마다의 토큰은 Hermes가 남기지 않는다(`token_count`가 늘 비어 있다). 읽은 때 어시스턴트 메시지의
  수와 세션의 API 호출 수가 같으면 그때의 누적 토큰이 그 수만큼의 호출의 몫이다. k번째와 k-1번째의 누적을
  모두 보았을 때만 둘의 차를 k번째 어시스턴트 메시지의 토큰으로 올린다. 아니면 null이다(어림하지 않는다).
"""
import json
import logging
import os
import sqlite3
import time
from collections.abc import Callable
from contextlib import closing
from pathlib import Path
from typing import Any

Post = Callable[[str, dict[str, Any]], tuple[int, dict[str, Any]]]
# Hermes의 기록을 읽는 사이(초). 올릴 것이 없어도 이만큼마다 살아 있다고 알린다.
POLL_SECONDS = 1.0
HEARTBEAT_SECONDS = 5.0
# Hermes가 끝난 뒤의 마지막 올리기가 서버에 닿지 않으면(서버를 다시 띄우는 중) 쉬어 가며 다시 올린다.
# 그 뒤에는 이 시도의 기록을 올릴 때가 없다.
FINISH_TRIES = 5
FINISH_WAIT = 2.0
# 서버가 같은 묶음을 받다가 오류(5xx)를 이만큼 잇달아 내면 그 묶음을 버린다. 서버에 닿지 않는 것(다시 띄우는 중)과
# 달리 묶음 안의 기록이 오류를 낼 수 있어서, 계속 남기면 그 뒤의 기록이 하나도 올라가지 못한다.
SERVER_ERROR_TRIES = 3
log = logging.getLogger(__name__)


def hermes_home() -> Path:
    return Path(os.environ.get("HERMES_HOME") or "~/.hermes").expanduser()


def state_db(profile_args: list[str]) -> Path:
    """`hermes`에 준 프로필 인자(`["-p", "yomori"]` 또는 빈 목록)의 `state.db`."""
    if "-p" in profile_args:
        return hermes_home() / "profiles" / profile_args[profile_args.index("-p") + 1] / "state.db"
    return hermes_home() / "state.db"


def short_tool(name: str | None) -> str | None:
    """Hermes가 MCP 도구에 붙이는 이름(`mcp__yomori_b__read_card`)에서 도구 이름(`read_card`)만."""
    if name and name.startswith("mcp__"):
        return name.rsplit("__", 1)[-1]
    return name


def parse_arguments(raw: Any) -> Any:
    if not isinstance(raw, str):
        return raw
    try:
        return json.loads(raw)
    except ValueError:
        return raw


def text_or_none(value: Any) -> str | None:
    return value if isinstance(value, str) else None


def as_text(content: Any) -> str | None:
    """메시지의 글. 글이 아니면(여러 조각의 내용) JSON으로 적는다."""
    if content is None or isinstance(content, str):
        return content
    if isinstance(content, bytes):
        return content.decode("utf-8", errors="replace")
    return json.dumps(content, ensure_ascii=False)


TOKENS = (
    "coalesce(input_tokens, 0) + coalesce(output_tokens, 0)"
    " + coalesce(cache_read_tokens, 0) + coalesce(cache_write_tokens, 0)"
)


class Trace:
    """작업 하나의 시도 하나. `prompt` → Hermes를 띄우고 `watch` → 도는 동안 `poll` → 끝나면 `finish`."""

    def __init__(self, post: Post, task_id: int, attempt: int) -> None:
        self.post, self.task_id, self.attempt = post, task_id, attempt
        self.pending: list[dict[str, Any]] = []
        self.sent_at = 0.0
        self.database: Path | None = None
        self.directory: str | None = None
        self.last_id = 0
        self.assistants = 0
        # API 호출 수 → 그때까지의 누적 토큰. 어시스턴트 메시지의 수와 API 호출 수가 같을 때만 적는다
        self.known: dict[int, int] = {0: 0}
        # 토큰을 아직 몰라 한 번 미룬 어시스턴트 메시지
        self.held: int | None = None
        self.final = False
        self.server_errors = 0

    def prompt(self, text: str) -> None:
        self.pending.append({"key": "prompt", "type": "prompt", "at": time.time(), "text": text})
        self.flush(force=True)

    def watch(self, database: Path, directory: str) -> None:
        self.database, self.directory = database, directory

    def poll(self) -> None:
        self.pending += self.read(last=False)
        self.flush()

    def finish(self, stdout: str | None) -> None:
        """Hermes가 끝났다. 남은 메시지를 읽고, Hermes의 기록에 마지막 답이 없으면 Hermes가 낸 답(stdout)을 올린다."""
        self.pending += self.read(last=True)
        if not self.final and stdout and stdout.strip():
            self.final = True
            self.pending.append({"key": "stdout", "type": "final", "at": time.time(), "text": stdout.strip()})
        for attempt in range(FINISH_TRIES):
            if self.flush(force=True) or attempt + 1 == FINISH_TRIES:
                break
            time.sleep(FINISH_WAIT)

    def flush(self, force: bool = False) -> bool:
        """쌓인 기록을 올린다. 서버가 받았으면(또는 받지 않기로 했으면) True다.

        서버에 닿지 않았으면 버리지 않고 남겨 두었다가 다음에 함께 올린다. 같은 key는 서버가 한 번만 받으므로 다시
        올려도 겹치지 않는다. 서버의 오류(5xx)이면 `SERVER_ERROR_TRIES`번까지 그렇게 하고 버린다. 받지 않기로 했으면
        (4xx, 시도가 없다 따위) 다시 보내도 같으니 버린다.
        """
        if not self.pending and not force and time.monotonic() - self.sent_at < HEARTBEAT_SECONDS:
            return True
        status, _ = self.post(f"{self.task_id}/events", {"attempt": self.attempt, "events": self.pending})
        self.sent_at = time.monotonic()
        if status == 0:
            return False
        if status >= 500:
            self.server_errors += 1
            if self.server_errors < SERVER_ERROR_TRIES:
                return False
            log.warning("작업 %s의 흐름 %d줄을 버린다: 서버가 %d번 잇달아 %d로 답했다",
                        self.task_id, len(self.pending), self.server_errors, status)
        self.pending, self.server_errors = [], 0
        return True

    def read(self, last: bool) -> list[dict[str, Any]]:
        if self.database is None or not self.database.exists():
            return []
        try:
            return self.read_messages(last)
        except (sqlite3.Error, OSError, ValueError, TypeError, KeyError, AttributeError):
            # Hermes의 기록을 읽지 못해도 작업은 돈다. 도구 호출은 서버의 기록으로 남는다.
            return []

    def read_messages(self, last: bool) -> list[dict[str, Any]]:
        """새 메시지를 줄로 바꾼다. Hermes는 메시지를 쓴 조금 뒤에 세션의 토큰을 늘리기도 한다(실호출에서 여섯 번에
        한 번). 앞 호출의 누적은 알고 이 호출의 누적만 모르는 어시스턴트 메시지는 한 번(`POLL_SECONDS`) 미룬다.
        그 뒤의 메시지도 차례를 지키려고 함께 기다린다. Hermes가 끝난 뒤(`last`)에는 미루지 않는다."""
        with closing(sqlite3.connect(self.database.as_uri() + "?mode=ro", uri=True, timeout=1)) as db:
            db.execute("BEGIN")
            sessions = db.execute(
                f"SELECT id, coalesce(api_call_count, 0), {TOKENS} FROM sessions WHERE cwd IN (?, ?)",
                # Hermes는 링크를 푼 실제 경로(os.getcwd)를 적는다. macOS의 임시 폴더(/var → /private/var) 따위
                (self.directory, os.path.realpath(self.directory)),
            ).fetchall()
            if not sessions:
                return []
            ids = [row[0] for row in sessions]
            marks = ",".join("?" * len(ids))
            rows = db.execute(
                f"SELECT id, role, content, tool_calls, tool_call_id, tool_name, timestamp FROM messages"
                f" WHERE session_id IN ({marks}) AND id > ? ORDER BY id", (*ids, self.last_id),
            ).fetchall()
            assistants = db.execute(
                f"SELECT count(*) FROM messages WHERE session_id IN ({marks}) AND role = 'assistant'", ids,
            ).fetchone()[0]
            db.execute("ROLLBACK")
        calls = sum(row[1] for row in sessions)
        if assistants == calls:
            self.known[calls] = sum(row[2] for row in sessions)
        events: list[dict[str, Any]] = []
        for message_id, role, content, tool_calls, tool_call_id, tool_name, at in rows:
            number = self.assistants + 1
            if (role == "assistant" and not last and self.held != message_id
                    and number - 1 in self.known and number not in self.known):
                self.held = message_id
                break
            self.last_id = message_id
            at = float(at) if isinstance(at, (int, float)) else time.time()
            # 행 하나를 읽지 못해도 앞뒤 행의 줄은 버리지 않는다
            try:
                if role == "assistant":
                    events += self.assistant(message_id, content, tool_calls, at)
                elif role == "tool":
                    events.append({
                        "key": f"m{message_id}", "type": "result", "at": at, "tokens": None,
                        "call_id": text_or_none(tool_call_id), "tool": short_tool(text_or_none(tool_name)),
                        "text": as_text(content),
                    })
            except (ValueError, TypeError, KeyError, AttributeError):
                log.warning("Hermes의 메시지 %s를 읽지 못했다", message_id, exc_info=True)
        return events

    def assistant(self, message_id: int, content: Any, tool_calls: Any, at: float) -> list[dict[str, Any]]:
        self.assistants += 1
        number = self.assistants
        tokens = self.known[number] - self.known[number - 1] if {number, number - 1} <= self.known.keys() else None
        try:
            calls = json.loads(tool_calls) if tool_calls else []
        except (ValueError, TypeError):
            calls = []
        calls = [call for call in calls if isinstance(call, dict)] if isinstance(calls, list) else []
        text = (as_text(content) or "").strip()
        events: list[dict[str, Any]] = []
        if text:
            if not calls:
                self.final = True
            events.append({"key": f"m{message_id}", "type": "speech" if calls else "final", "at": at, "text": text})
        for index, call in enumerate(calls):
            function = call.get("function") if isinstance(call.get("function"), dict) else {}
            events.append({
                "key": f"m{message_id}.{index}", "type": "call", "at": at,
                "call_id": text_or_none(call.get("id") or call.get("call_id")),
                "tool": short_tool(text_or_none(function.get("name"))),
                "arguments": parse_arguments(function.get("arguments")),
            })
        # 이 호출(어시스턴트 메시지 하나)의 토큰은 그 메시지의 첫 줄에만 둔다. 더하면 시도의 토큰이 된다.
        for index, event in enumerate(events):
            event["tokens"] = tokens if index == 0 else None
        return events

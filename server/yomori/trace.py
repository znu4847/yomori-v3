"""v3 에이전트 흐름: 작업 하나의 에이전트가 한 일을 시간순으로 남기고 내준다. 주소는 `yomori/api/trace.py`.

출처는 둘이다(2026-12-13에 실제 Hermes로 확인한 것은 docs/design.md의 "에이전트 흐름").
- 작업꾼: 지시문과, Hermes가 돌면서 프로필의 `state.db`에 한 건씩 쓰는 메시지(에이전트의 말, 도구 호출,
  도구 결과, 마지막 답)를 1초마다 읽어 올린다(`POST /api/agent/tasks/{id}/events`).
- 서버: 도구 호출마다 `tool_call`에 인자, 거절 이유, 도구가 돌려준 result를 남긴다.

Hermes의 도구 결과가 올라오면 서버가 그 호출을 같은 시도의 `tool_call` 줄과 잇고(`call_id`), 거절이면
`refused`, 아니면 `result`로 남기며 글은 서버의 것을 쓴다. 시도가 닫힐 때 Hermes의 기록과 잇지 못한
`tool_call` 줄은 서버의 기록만으로 흐름에 붙인다. 줄의 순서(`seq`)는 서버가 받은 차례이고 바뀌지 않는다.
같은 `key`는 한 번만 받는다.
"""
import json
import re
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from yomori import usage
from yomori.models import AgentEvent, Task, TaskAttempt, ToolCall, Word

# 작업꾼이 이만큼 아무것도 올리지 않으면 답을 기다리는 중으로 보지 않는다(작업꾼은 5초마다 올린다).
WAITING_WINDOW = timedelta(seconds=20)
# 작업꾼이 올리는 줄. `refused`는 서버만 정한다.
WORKER_TYPES = ("prompt", "speech", "call", "result", "final", "error")
PAGE = 500
STATUS = {"대기": "queued", "진행 중": "running", "끝남": "done", "실패": "failed"}
NO_SERVER_RECORD = "서버에 이 호출의 기록이 없습니다"
NO_HERMES_RECORD = "시도가 닫힐 때까지 Hermes의 기록에서 이 호출을 찾지 못했습니다"
# 서버만의 호출(`server-<id>`)에 붙인 call_id의 머리
SERVER_CALL = "server-"
# 모델 응답 하나: Hermes의 어시스턴트 메시지 하나다. 작업꾼은 그 메시지의 말을 `m<id>`, 도구 호출을 `m<id>.<i>`,
# 말이 없고 호출도 없으면 마지막 답을 `m<id>`로 올리고(`yomori/hermes_trace.py`), 서버는 key 앞에 시도의 번호를
# 붙인다(`1.m8583.0`). 그 메시지의 토큰은 첫 줄에만 있다. 도구 결과(`m<도구 메시지 id>`)는 다른 메시지라 key로
# 묶지 않고 call_id로 그 호출의 응답에 붙인다. 이 모양이 아닌 줄(지시문, 서버만의 호출, 예전 기록)은 응답이 없다.
RESPONSE_KEY = re.compile(r"(\d+)\.m(\d+)(?:\.\d+)?")
RESPONSE_TYPES = ("speech", "call", "final")
ANSWER_TYPES = ("result", "refused", "error")


def iso(value: datetime | None) -> str | None:
    return value.astimezone().isoformat(timespec="milliseconds") if value is not None else None


def attempt_rows(session: Session, task_id: int) -> list[TaskAttempt]:
    return list(session.scalars(select(TaskAttempt).where(TaskAttempt.task_id == task_id).order_by(TaskAttempt.number)))


def open_attempt(session: Session, task: Task, now: datetime) -> TaskAttempt:
    """작업꾼이 작업을 받아 갔다. 시도의 번호는 앞서 실패한 시도의 수(`attempts`) + 1이고, 이미 쓴 번호보다 크다
    (손으로 `attempts`를 되돌린 작업도 앞 시도의 기록과 섞이지 않게). 닫히지 않은 앞 시도는 여기서 닫는다."""
    last = session.scalar(select(TaskAttempt).where(TaskAttempt.task_id == task.id)
                          .order_by(TaskAttempt.number.desc()).limit(1))
    if last is not None and last.ended_at is None:
        last.ended_at, last.outcome = now, "대기"
    number = max(task.attempts, last.number if last is not None else 0) + 1
    attempt = TaskAttempt(task_id=task.id, number=number, started_at=now)
    session.add(attempt)
    session.flush()
    return attempt


def open_row(session: Session, task_id: int) -> TaskAttempt | None:
    return session.scalar(select(TaskAttempt).where(
        TaskAttempt.task_id == task_id, TaskAttempt.ended_at.is_(None),
    ).order_by(TaskAttempt.number.desc()).limit(1))


def note_tokens(session: Session, task: Task, tokens: int | None) -> None:
    """작업꾼이 알린 이 시도의 토큰. 어림(죽인 Hermes)이면 None으로 둔다. 작업 목록은 어림을 내지 않는다."""
    if (row := open_row(session, task.id)) is not None:
        row.tokens = tokens


def current_attempt(session: Session, task: Task) -> int:
    """지금 도는 시도의 번호. 시도의 기록이 없으면(흐름이 생기기 전에 받아 간 작업) `attempts` + 1이다."""
    number = session.scalar(select(TaskAttempt.number).where(TaskAttempt.task_id == task.id)
                            .order_by(TaskAttempt.number.desc()).limit(1))
    return number if number is not None else task.attempts + 1


def append(session: Session, task_id: int, attempt: int, key: str, type: str, at: datetime, **fields: Any) -> bool:
    """흐름에 한 줄을 붙인다. 같은 key가 있으면 붙이지 않고 False다. 부르는 쪽이 작업의 줄을 잠가 둔다."""
    if session.scalar(select(AgentEvent.id).where(AgentEvent.task_id == task_id, AgentEvent.key == key)):
        return False
    seq = (session.scalar(select(func.max(AgentEvent.seq)).where(AgentEvent.task_id == task_id)) or 0) + 1
    session.add(AgentEvent(task_id=task_id, attempt=attempt, seq=seq, key=key, type=type, at=at, **fields))
    session.flush()
    return True


def plain_arguments(arguments: Any) -> Any:
    """서버의 `tool_call.arguments`와 견줄 꼴. 서버는 task_id를 빼고 남긴다."""
    if isinstance(arguments, dict):
        return {key: value for key, value in arguments.items() if key != "task_id"}
    return arguments


# MCP 층(pydantic의 느슨한 변환)이 참거짓으로 받는 글과 수
TRUE_WORDS = frozenset({"true", "t", "yes", "y", "on", "1"})
FALSE_WORDS = frozenset({"false", "f", "no", "n", "off", "0"})


def same_value(hermes: Any, server: Any) -> bool:
    """MCP 층이 Hermes의 값 `hermes`를 바꿔 서버에 `server`로 넘겼을 수 있는가."""
    if isinstance(server, bool):
        if isinstance(hermes, bool):
            return hermes == server
        if isinstance(hermes, (int, float)) and hermes in (0, 1):
            return bool(hermes) == server
        if isinstance(hermes, str):
            word = hermes.lower()
            return word in (TRUE_WORDS if server else FALSE_WORDS)
        return False
    if hermes == server:
        return True
    if isinstance(server, (int, float)) and isinstance(hermes, str):
        try:
            return float(hermes.strip()) == server
        except ValueError:
            return False
    return False


def same_arguments(hermes: Any, server: Any) -> bool:
    """Hermes가 적은 인자와 서버가 받은 인자가 같은 호출의 것인가. MCP 층(pydantic)은 모르는 인자를 버리고
    값을 바꾼다(`"5"`→5, `"true"`→True). 그래서 서버가 받은 인자 이름마다 Hermes에도 있고 같은 값으로 바뀌는지만
    본다. 서버가 받은 인자가 Hermes에 없으면(빠진 인자) 다른 호출이다."""
    hermes = plain_arguments(hermes)
    if not isinstance(hermes, dict) or not isinstance(server, dict):
        return hermes == server
    return all(name in hermes and same_value(hermes[name], server[name]) for name in server)


def latest_call(session: Session, task_id: int, attempt: int, call_id: str) -> AgentEvent | None:
    return session.scalar(select(AgentEvent).where(
        AgentEvent.task_id == task_id, AgentEvent.attempt == attempt, AgentEvent.type == "call",
        AgentEvent.call_id == call_id,
    ).order_by(AgentEvent.seq.desc()).limit(1))


def answered(session: Session, call: AgentEvent) -> bool:
    """그 호출 줄 뒤에 같은 시도, 같은 call_id의 답이 있는가. 공급자가 call_id를 다시 써도 앞 호출의 답으로 보지 않는다."""
    return session.scalar(select(AgentEvent.id).where(
        AgentEvent.task_id == call.task_id, AgentEvent.attempt == call.attempt, AgentEvent.call_id == call.call_id,
        AgentEvent.type.in_(("result", "refused")), AgentEvent.seq > call.seq,
    ).limit(1)) is not None


def find_tool_call(session: Session, task_id: int, attempt: int, tool: str | None, arguments: Any) -> ToolCall | None:
    """Hermes의 호출 하나에 맞는, 아직 잇지 않은 서버의 호출: 같은 시도, 같은 도구, 같은 인자 가운데 먼저 부른 것.
    맞는 것이 없으면(MCP 층이 인자를 받지 않아 서버에 닿지 않은 호출) 없다."""
    rows = session.scalars(select(ToolCall).where(
        ToolCall.task_id == task_id, ToolCall.attempt == attempt, ToolCall.call_id.is_(None), ToolCall.tool == tool,
    ).order_by(ToolCall.id))
    return next((row for row in rows if same_arguments(arguments, row.arguments)), None)


def answer_fields(call: ToolCall) -> tuple[str, dict[str, Any]]:
    if call.ok:
        return "result", {"text": json.dumps(call.result, ensure_ascii=False), "message": None}
    return "refused", {"text": None, "message": call.message}


UNTRUSTED = re.compile(r"\A<untrusted_tool_result[^>]*>\n.*?\n\n(.*)\n</untrusted_tool_result>\s*\Z", re.S)


def unwrap(content: str | None) -> str | None:
    """Hermes가 도구 결과에 두르는 안내문을 벗긴다. `{"result": "..."}`이면 그 안의 글이다."""
    if content is None:
        return None
    if match := UNTRUSTED.match(content):
        content = match.group(1)
    try:
        inner = json.loads(content)
    except ValueError:
        return content
    if isinstance(inner, dict) and set(inner) == {"result"} and isinstance(inner["result"], str):
        return inner["result"]
    return content


def taken_by_server_call(session: Session, task_id: int, attempt: int, call_id: str | None,
                         call: dict[str, Any] | None = None) -> bool:
    """이 Hermes의 호출(결과이면 그 호출)이 이미 서버만의 호출(`server-<id>`)로 흐름에 붙었는가(`add_call`이 이었다).
    호출 `call`을 주면 도구와 인자까지 같은 것만 본다. 공급자가 call_id를 다시 쓰면 같은 id의 다른 호출이 온다."""
    if not call_id:
        return False
    rows = session.scalars(select(ToolCall).where(
        ToolCall.task_id == task_id, ToolCall.attempt == attempt, ToolCall.call_id == call_id,
    ).order_by(ToolCall.id))
    for row in rows:
        if call is not None and (row.tool != call.get("tool") or not same_arguments(call.get("arguments"), row.arguments)):
            continue
        if session.scalar(select(AgentEvent.id).where(
            AgentEvent.task_id == task_id, AgentEvent.attempt == attempt, AgentEvent.type == "call",
            AgentEvent.call_id == f"{SERVER_CALL}{row.id}",
        ).limit(1)) is not None:
            return True
    return False


def add_call(session: Session, task_id: int, attempt: int, key: str, at: datetime, fields: dict[str, Any]) -> bool:
    """Hermes의 도구 호출 하나. 서버가 시도를 먼저 닫아(호출 한도, 10분 되돌림) 이 호출이 이미 서버의 기록만으로
    (`server-<id>`) 흐름에 붙었으면 다시 붙이지 않고 그 호출에 잇는다(그 호출의 결과도 붙이지 않는다)."""
    if session.scalar(select(AgentEvent.id).where(AgentEvent.task_id == task_id, AgentEvent.key == key)):
        return False
    call_id = fields.get("call_id")
    if call_id:
        rows = session.scalars(select(ToolCall).where(
            ToolCall.task_id == task_id, ToolCall.attempt == attempt, ToolCall.tool == fields.get("tool"),
            ToolCall.call_id.startswith(SERVER_CALL),
        ).order_by(ToolCall.id))
        if (row := next((row for row in rows if same_arguments(fields.get("arguments"), row.arguments)), None)):
            row.call_id = call_id
            session.flush()
            return False
        # 이미 이은 호출을 다시 올렸다(서버는 받았으나 작업꾼이 답을 받지 못했다)
        if taken_by_server_call(session, task_id, attempt, call_id, fields):
            return False
    names = ("tokens", "text", "call_id", "tool", "arguments", "message")
    return append(session, task_id, attempt, key, "call", at, **{name: fields.get(name) for name in names})


def add_result(session: Session, task_id: int, attempt: int, key: str, at: datetime, fields: dict[str, Any]) -> bool:
    """Hermes의 도구 결과 하나. 서버의 호출과 이으면 서버가 아는 결과나 거절 이유로 남긴다."""
    call_id = fields.get("call_id")
    call = latest_call(session, task_id, attempt, call_id) if call_id else None
    if call is not None and answered(session, call):
        return False
    # 흐름에 그 id의 호출 줄이 없고 서버만의 호출로 이었으면 서버의 결과가 이미 있다
    if call is None and taken_by_server_call(session, task_id, attempt, call_id):
        return False
    tool = call.tool if call is not None else fields.get("tool")
    row = find_tool_call(session, task_id, attempt, tool, call.arguments) if call is not None else None
    if row is None:
        return append(session, task_id, attempt, key, "result", at, tokens=fields.get("tokens"), call_id=call_id,
                      tool=tool, text=unwrap(fields.get("text")), message=NO_SERVER_RECORD)
    row.call_id = call_id
    type, answer = answer_fields(row)
    return append(session, task_id, attempt, key, type, at, tokens=fields.get("tokens"), call_id=call_id, tool=tool, **answer)


def lock_task(session: Session, task_id: int) -> Task | None:
    """작업의 줄을 고쳐 쓰기 잠금으로 잡는다. 동시에 온 기록이 같은 seq를 받지 않게다."""
    session.execute(update(Task).where(Task.id == task_id).values(status=Task.status))
    return session.get(Task, task_id)


def add_events(session: Session, task_id: int, attempt: int, events: list[dict[str, Any]], now: datetime) -> tuple[int, dict[str, Any]]:
    """작업꾼이 올린 기록. 빈 목록이면 살아 있다는 알림만이다. 그 시도가 이미 닫혔어도 받는다(늦게 온 기록)."""
    task = lock_task(session, task_id)
    if task is None:
        session.rollback()
        return 404, {"code": "not_found", "message": "그런 작업이 없다"}
    row = session.scalar(select(TaskAttempt).where(TaskAttempt.task_id == task_id, TaskAttempt.number == attempt))
    if row is None:
        session.rollback()
        return 409, {"code": "conflict", "message": f"그런 시도가 없다: {attempt}"}
    added = 0
    for event in events:
        at = datetime.fromtimestamp(event["at"], timezone.utc) if event.get("at") is not None else now
        key = f"{attempt}.{event['key']}"
        if event["type"] == "result":
            added += add_result(session, task_id, attempt, key, at, event)
            continue
        if event["type"] == "call":
            added += add_call(session, task_id, attempt, key, at, event)
            continue
        fields = {name: event.get(name) for name in ("tokens", "text", "call_id", "tool", "arguments", "message")}
        added += append(session, task_id, attempt, key, event["type"], at, **fields)
    if row.ended_at is None:
        row.seen_at = now
    session.commit()
    return 200, {"added": added}


def end_attempt(session: Session, task: Task, now: datetime, outcome: str, reason: str | None) -> None:
    """작업의 지금 시도가 끝났다. 결과, 실패, 다시 큐로 돌림(대기) 모두 여기를 지난다.

    작업이 진행 중이었을 때만 흐름에 남긴다. 잇지 못한 서버의 호출을 붙이고, 끝남이 아니면 까닭을 `error`로 남긴다.
    """
    row = open_row(session, task.id)
    if row is None and task.status != "진행 중":
        return
    lock_task(session, task.id)
    if row is None:
        # 흐름이 생기기 전에 받아 간 작업. 시도를 남겨 두어 다음 시도의 번호와 줄의 key가 겹치지 않게 한다
        row = TaskAttempt(task_id=task.id, number=current_attempt(session, task), started_at=task.claimed_at or now)
        session.add(row)
    row.ended_at, row.outcome = now, outcome
    number = row.number
    leftovers = session.scalars(select(ToolCall).where(
        ToolCall.task_id == task.id, ToolCall.attempt == number, ToolCall.call_id.is_(None),
    ).order_by(ToolCall.id))
    for call in leftovers:
        attach_leftover(session, task.id, number, call)
    if outcome != "끝남" and reason:
        append(session, task.id, number, f"{number}.end", "error", now, message=reason)
    session.flush()


def attach_leftover(session: Session, task_id: int, number: int, call: ToolCall) -> None:
    """Hermes의 기록으로 잇지 못한 서버의 호출. 답이 아직 없는 Hermes의 호출과 맞으면 그 답으로 붙이고,
    없으면 서버의 기록만으로 호출과 답을 붙인다."""
    waiting = session.scalars(select(AgentEvent).where(
        AgentEvent.task_id == task_id, AgentEvent.attempt == number, AgentEvent.type == "call",
        AgentEvent.tool == call.tool,
    ).order_by(AgentEvent.seq))
    open_calls = [event for event in waiting if event.call_id and not answered(session, event)]
    match = next((event for event in open_calls if same_arguments(event.arguments, call.arguments)), None)
    type, answer = answer_fields(call)
    if match is not None:
        call.call_id = match.call_id
        append(session, task_id, number, f"{number}.tool{call.id}.answer", type, call.created_at,
               tokens=None, call_id=match.call_id, tool=call.tool, **answer)
        return
    call.call_id = f"{SERVER_CALL}{call.id}"
    append(session, task_id, number, f"{number}.tool{call.id}.call", "call", call.created_at,
           call_id=call.call_id, tool=call.tool, arguments=call.arguments, message=NO_HERMES_RECORD)
    append(session, task_id, number, f"{number}.tool{call.id}.answer", type, call.created_at,
           call_id=call.call_id, tool=call.tool, **answer)


# 화면이 읽는 것

def waiting(task: Task, attempts: list[TaskAttempt], now: datetime) -> bool:
    """에이전트나 도구의 답을 실제로 기다리는 중인가: 작업이 진행 중이고, 그 시도의 작업꾼이 최근에 기록을 올렸다."""
    if task.status != "진행 중" or not attempts:
        return False
    last = attempts[-1]
    return last.ended_at is None and last.seen_at is not None and now - last.seen_at <= WAITING_WINDOW


def response_of(key: str, type: str) -> tuple[int, int] | None:
    """그 줄이 든 모델 응답(시도의 번호, Hermes 메시지 id). 모르면 None."""
    if type not in RESPONSE_TYPES or (match := RESPONSE_KEY.fullmatch(key)) is None:
        return None
    return int(match[1]), int(match[2])


def response_count(session: Session, task_ids: list[int]) -> int:
    """작업들의 모델 응답 수. 응답을 가를 수 있는 줄(`response_of`)의 응답만 센다."""
    if not task_ids:
        return 0
    rows = session.execute(select(AgentEvent.task_id, AgentEvent.key, AgentEvent.type).where(
        AgentEvent.task_id.in_(task_ids), AgentEvent.type.in_(RESPONSE_TYPES),
    )).all()
    return len({(task_id, response) for task_id, key, type in rows if (response := response_of(key, type)) is not None})


def response_numbers(session: Session, task_id: int) -> dict[int, int]:
    """줄(seq)마다 그 줄이 든 모델 응답의 차례(작업 안에서 1부터, 처음 나온 차례). 도구 결과는 call_id로 그 호출의
    응답에 붙는다. 응답을 가를 수 없는 줄은 없다. 쪽으로 나눠 내주어도 번호가 같도록 작업의 줄을 다 본다."""
    rows = session.execute(select(
        AgentEvent.seq, AgentEvent.attempt, AgentEvent.key, AgentEvent.type, AgentEvent.call_id,
    ).where(
        AgentEvent.task_id == task_id,
    ).order_by(AgentEvent.seq)).all()
    order: dict[tuple[int, int], int] = {}
    calls: dict[tuple[int, str], int] = {}
    numbers: dict[int, int] = {}
    for seq, attempt, key, type, call_id in rows:
        if (response := response_of(key, type)) is not None:
            number = order.setdefault(response, len(order) + 1)
            numbers[seq] = number
            if type == "call" and call_id:
                calls[(attempt, call_id)] = number
        elif type in ANSWER_TYPES and call_id and (number := calls.get((attempt, call_id))) is not None:
            numbers[seq] = number
    return numbers


def event_body(event: AgentEvent, response: int | None = None) -> dict[str, Any]:
    body: dict[str, Any] = {
        "seq": event.seq, "type": event.type, "at": iso(event.at), "tokens": event.tokens, "attempt": event.attempt,
        # 모델 응답의 차례(`response_numbers`). 가를 수 없으면 null
        "response": response,
    }
    for name in ("text", "call_id", "tool", "arguments", "message"):
        if (value := getattr(event, name)) is not None:
            body[name] = value
    return body


def events_page(session: Session, task_id: int, after: int, now: datetime) -> tuple[int, dict[str, Any]]:
    task = session.get(Task, task_id)
    if task is None:
        return 404, {"code": "not_found", "message": "그런 작업이 없습니다"}
    attempts = attempt_rows(session, task_id)
    events = list(session.scalars(select(AgentEvent).where(
        AgentEvent.task_id == task_id, AgentEvent.seq > after,
    ).order_by(AgentEvent.seq).limit(PAGE)))
    responses = response_numbers(session, task_id) if events else {}
    return 200, {
        "task": {
            "id": task.id, "status": STATUS[task.status], "waiting": waiting(task, attempts, now),
            "attempt": attempts[-1].number if attempts else None,
        },
        "events": [event_body(event, responses.get(event.seq)) for event in events],
        "next": events[-1].seq if events else after,
    }


def target_text(session: Session, task: Task) -> str | None:
    """사람이 읽을 대상: 카드 한자(`雪`), 단어 몇 개(`積雪 外 5`), 한자 몇 자."""
    if task.kind == "card_agent" and isinstance(task.input, dict) and task.input.get("kanji"):
        return task.input["kanji"]
    target = task.target or {}
    names: list[str] = []
    if word_ids := target.get("word"):
        surfaces = dict(session.execute(select(Word.id, Word.surface).where(Word.id.in_(word_ids))).all())
        names = [surfaces[word_id] for word_id in word_ids if word_id in surfaces]
    elif chars := target.get("kanji"):
        names = list(chars)
    if not names:
        return None
    return names[0] if len(names) == 1 else f"{names[0]} 外 {len(names) - 1}"


def elapsed(task: Task, attempts: list[TaskAttempt], now: datetime) -> float | None:
    """시도마다 받아 간 때부터 닫힌 때(진행 중이면 지금)까지를 더한 초."""
    if attempts:
        seconds = sum(((row.ended_at or now) - row.started_at).total_seconds() for row in attempts)
    elif task.claimed_at is not None:
        # 흐름이 생기기 전에 받아 간 작업
        seconds = ((task.finished_at or now) - task.claimed_at).total_seconds()
    else:
        return None
    return round(max(seconds, 0.0), 1)


def task_tokens(task: Task, attempts: list[TaskAttempt]) -> int | None:
    """끝난 시도들의 토큰을 더한 것. 작업꾼이 시도를 마치며 알린다. 끝난 시도가 없거나, 토큰을 모르는 시도
    (작업꾼이 죽었거나, 시간이 다 되어 죽인 Hermes의 어림)가 있으면 모른다."""
    if not attempts:
        # 흐름이 생기기 전의 작업. 받아 간 적이 없으면 아직 모른다
        return task.tokens if task.status in ("끝남", "실패") or task.attempts > 0 else None
    ended = [row for row in attempts if row.ended_at is not None]
    if not ended or any(row.tokens is None for row in ended):
        return None
    return sum(row.tokens for row in ended)


def run_tasks(session: Session, run_id: int, now: datetime) -> list[dict[str, Any]]:
    tasks = list(session.scalars(select(Task).where(Task.run_id == run_id).order_by(Task.id)))
    ids = [task.id for task in tasks]
    calls = dict(session.execute(
        select(ToolCall.task_id, func.count()).where(ToolCall.task_id.in_(ids)).group_by(ToolCall.task_id)
    ).all())
    attempts: dict[int, list[TaskAttempt]] = {task_id: [] for task_id in ids}
    for row in session.scalars(select(TaskAttempt).where(TaskAttempt.task_id.in_(ids)).order_by(TaskAttempt.number)):
        attempts[row.task_id].append(row)
    used = usage.by_task(session, ids)
    items = []
    for task in tasks:
        rows = attempts[task.id]
        started = rows[0].started_at if rows else task.claimed_at
        items.append({
            "id": task.id, "kind": task.kind, "target": target_text(session, task), "status": STATUS[task.status],
            "calls": calls.get(task.id, 0),
            "tokens": task_tokens(task, rows),
            # 토큰의 종류와 가격(`yomori/usage.py`). 쓴 토큰의 기록이 없으면 None
            "usage": used.get(task.id),
            "started_at": iso(started), "elapsed_s": elapsed(task, rows, now),
        })
    return items

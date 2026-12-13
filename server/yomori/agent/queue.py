"""작업 큐. 받아 가기, 결과 돌려주기, 실패 알리기. 주소는 `yomori/api/agent.py`에 있다."""
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.orm import Session, aliased

from yomori.agent.kinds import HANDLERS, OutputError
from yomori.agent.tokens import next_reset, record_tokens, tokens_today
from yomori.config import Settings
from yomori.agent.tool_prompts import prompt_version, uses_tools
from yomori.importer.tasks import ACTIVE_STATUSES, BACKGROUND_KINDS, HOLDING_TASKS, close_finished_runs, mode_a_input
from yomori.models import Task, Word
from yomori.trace import end_attempt, note_tokens, open_attempt

# v3 방식 B와 C의 에이전트. 한 넣기 안에서 한자 에이전트가 먼저, 단어를 보는 에이전트가 그다음이다.
KANJI_AGENT = "kanji_agent"
WORD_AGENTS = ("card_agent", "word_agent")
CLAIM_TIMEOUT = timedelta(minutes=10)
MAX_ATTEMPTS = 3
# 할 일이 없을 때 작업꾼이 쉬는 시간. 한도에 닿았을 때는 길게 쉬되 09:00을 넘겨 쉬지 않는다.
WAIT_EMPTY = 30
WAIT_TOKEN_LIMIT = 300


@dataclass(frozen=True)
class Outcome:
    status: int
    body: dict[str, Any]


def error(status: int, code: str, message: str) -> Outcome:
    return Outcome(status, {"code": code, "message": message})


def paused(session: Session, settings: Settings, now: datetime) -> bool:
    return tokens_today(session, now) >= settings.token_pause_at


def queue_length(session: Session) -> int:
    return session.scalar(select(func.count()).select_from(Task).where(Task.status.in_(ACTIVE_STATUSES)))


def settle(
    session: Session, task: Task, status: str, now: datetime, reason: str | None = None, *, end: bool = True,
) -> None:
    """작업을 끝남이나 실패로 굳힌다. 단어의 `agent_done`과 실행 기록의 끝 시각을 맞춘다.

    `end`이면 진행 중이던 시도를 닫아 에이전트 흐름에 남긴다. `give_back`은 먼저 닫고 False로 부른다.
    """
    if end:
        end_attempt(session, task, now, status, reason)
    task.status, task.finished_at, task.reason = status, now, reason
    session.flush()
    handler = HANDLERS.get(task.kind)
    if status == "실패" and handler is not None and handler.failed is not None:
        handler.failed(session, task)
    # 뒤에서 도는 종류(예문, 관련 단어 다시 보기)는 `agent_done`을 켜지 않고, 남은 작업으로 세지도 않는다.
    word_ids = set((task.target or {}).get("word", [])) if task.kind not in BACKGROUND_KINDS else set()
    if word_ids:
        for target in session.scalars(select(Task.target).where(*HOLDING_TASKS)):
            word_ids.difference_update((target or {}).get("word", []))
        for word in session.scalars(select(Word).where(Word.id.in_(word_ids))):
            word.agent_done = True
    close_finished_runs(session, now)


def give_back(session: Session, task: Task, now: datetime, reason: str, *, retry: bool = True) -> None:
    """시도 하나가 실패했다. 다시 큐로 돌리거나, 세 번째이면 실패로 둔다."""
    again = retry and task.attempts + 1 < MAX_ATTEMPTS
    end_attempt(session, task, now, "대기" if again else "실패", reason)
    task.attempts += 1
    if again:
        task.status, task.claimed_at, task.reason = "대기", None, reason
    else:
        settle(session, task, "실패", now, reason, end=False)
    # 앱의 세션은 저절로 내보내지 않는다(sqladmin이 autoflush를 끈다). 뒤의 조회가 보도록 내보낸다.
    session.flush()


def requeue_stale(session: Session, now: datetime) -> None:
    stale = session.scalars(select(Task).where(
        Task.status == "진행 중", Task.claimed_at < now - CLAIM_TIMEOUT,
    ).order_by(Task.id))
    for task in stale:
        give_back(session, task, now, "받아 간 뒤 10분 안에 결과가 오지 않았다")


def claim(session: Session, settings: Settings, now: datetime, kinds: list[str] | None = None) -> dict[str, Any]:
    requeue_stale(session, now)
    if paused(session, settings, now):
        session.commit()
        wait = min(WAIT_TOKEN_LIMIT, max(1, int((next_reset(now) - now.astimezone()).total_seconds())))
        return {"task": None, "wait_seconds": wait, "reason": "token_limit"}

    wanted = [kind for kind in (kinds or HANDLERS) if kind in HANDLERS]
    # 임시 한자의 음훈은 설정이 꺼져 있으면 내주지 않는다. 큐에 남겨 두었다가 다시 켜면 준다(35).
    if not settings.provisional_readings:
        wanted = [kind for kind in wanted if kind != "kanji_readings"]
    # v3 방식 B와 C: 한자 에이전트(`kanji_agent`, C에만 있다)가 다 끝나야 단어를 보는 에이전트(`card_agent`, `word_agent`)를
    # 주고, 에이전트가 다 끝나야 그 넣기의 다른 작업을 준다. 단어를 볼 때 한자의 뜻과 음훈이 이미 차 있게 하려는 것이다.
    # 한자 에이전트는 넣기를 가리지 않고 본다. 앞선 넣기가 묻고 있는 한자는 다음 넣기가 다시 올리지 않으므로,
    # 그 한자가 든 단어를 다음 넣기의 에이전트가 먼저 보지 않게 한다.
    agent = aliased(Task)
    kanji_agents_left = select(agent.id).where(agent.kind == KANJI_AGENT, agent.status.in_(ACTIVE_STATUSES)).exists()

    def left(kinds: tuple[str, ...]):
        return select(agent.id).where(
            agent.run_id == Task.run_id, agent.kind.in_(kinds), agent.status.in_(ACTIVE_STATUSES),
        ).exists()

    task = session.scalar(
        select(Task).where(Task.status == "대기", Task.kind.in_(wanted))
        .where(or_(
            Task.kind == KANJI_AGENT,
            and_(Task.kind.in_(WORD_AGENTS), ~kanji_agents_left),
            ~left((KANJI_AGENT, *WORD_AGENTS)),
        ))
        # 뒤에서 도는 종류(예문, 관련 단어 다시 보기)는 다른 작업이 남지 않았을 때 준다.
        # 화면 입력이 먼저다. 그 안에서는 먼저 등록한 단어의 작업부터 준다.
        .order_by(
            case((Task.kind.in_(BACKGROUND_KINDS), 1), else_=0),
            case((Task.origin == "화면 입력", 0), else_=1), Task.intake_id, Task.created_at, Task.id,
        ).limit(1)
    )
    if task is None:
        session.commit()
        return {"task": None, "wait_seconds": WAIT_EMPTY, "reason": "empty"}
    task.status, task.claimed_at = "진행 중", now
    attempt = open_attempt(session, task, now)
    prepare = HANDLERS[task.kind].prepare
    if prepare is not None:
        prepare(session, task)
    # v3: 방식과 지시문의 판을 적는다. A에서 도구를 쓰는 종류는 입력을 A의 모양으로 내준다.
    # 저장된 입력은 v2 모양 그대로 둔다. 결과를 넣는 코드가 그것을 읽는다.
    mode = task.mode or "v2"
    task.prompt_version = prompt_version(task.kind, mode)
    given = mode_a_input(task.kind, task.input, task.target) if uses_tools(task.kind, mode) else task.input
    # v3 실험실: 넣기에 정해 둔 모델과 공급자를 함께 내준다. 작업꾼은 자기 환경이 아니라 이것으로 부른다.
    # 실제로 부른 모델은 결과나 실패가 올 때 작업꾼이 알린다. 그 전에는 넣기의 모델을 적어 둔다.
    run = task.run
    chosen_model, chosen_provider = (run.model, run.provider) if run is not None else (None, None)
    task.model = chosen_model
    session.commit()
    return {"task": {"id": task.id, "kind": task.kind, "input": given, "mode": mode,
                     "model": chosen_model, "provider": chosen_provider, "attempt": attempt.number}}


def result(
    session: Session, task_id: int, output: Any, tokens: int, now: datetime, model: str | None = None,
    usage: dict[str, Any] | None = None,
) -> Outcome:
    task = session.get(Task, task_id)
    if task is None:
        return error(404, "not_found", "그런 작업이 없다")
    if task.status == "끝남":
        # 같은 결과가 두 번 와도 한 번만 넣는다. 토큰도 다시 세지 않는다.
        return Outcome(200, {"status": task.status, "duplicate": True})
    if task.status != "진행 중":
        return error(409, "conflict", f"받아 간 작업이 아니다. 지금 상태는 {task.status}")

    record_tokens(session, task, tokens, now, usage, model)
    note_tokens(session, task, tokens)
    task.output = output
    if model:
        task.model = model
    handler = HANDLERS.get(task.kind)
    try:
        if handler is None:
            raise OutputError(f"결과를 넣을 줄 모르는 종류다: {task.kind}")
        try:
            handler.check(task, output)
        except OutputError:
            raise
        except Exception as exc:
            # 검사가 미처 가리지 못한 값이다. 모양이 틀린 것으로 다룬다.
            raise OutputError(f"모양을 검사하지 못했다: {exc!r}") from exc
    except OutputError as exc:
        give_back(session, task, now, f"출력의 모양이 맞지 않는다. {exc}")
        session.commit()
        return error(400, "invalid", str(exc))

    try:
        handler.apply(session, task, output)
        settle(session, task, "끝남", now)
        session.commit()
    except Exception as exc:
        # 넣다가 오류가 났다. 넣던 것은 되돌리되 이 시도가 쓴 토큰과 시도한 수는 남긴다.
        session.rollback()
        task = session.get(Task, task_id)
        record_tokens(session, task, tokens, now, usage, model)
        note_tokens(session, task, tokens)
        task.output = output
        if model:
            task.model = model
        give_back(session, task, now, f"결과를 넣다가 오류가 났다. {exc!r}")
        session.commit()
        return error(500, "server_error", "결과를 넣다가 오류가 났다")
    return Outcome(200, {"status": task.status})


def fail(
    session: Session, task_id: int, reason: str, tokens: int, retry: bool, now: datetime, model: str | None = None,
    estimated: bool = False, usage: dict[str, Any] | None = None,
) -> Outcome:
    """`estimated`: 작업꾼이 토큰을 어림했다(죽인 Hermes). 하루 토큰에는 세되 작업 목록에는 내지 않는다."""
    task = session.get(Task, task_id)
    if task is None:
        return error(404, "not_found", "그런 작업이 없다")
    if task.status != "진행 중":
        return error(409, "conflict", f"받아 간 작업이 아니다. 지금 상태는 {task.status}")
    record_tokens(session, task, tokens, now, None if estimated else usage, model)
    note_tokens(session, task, None if estimated else tokens)
    if model:
        task.model = model
    give_back(session, task, now, reason, retry=retry)
    session.commit()
    return Outcome(200, {"status": task.status, "attempts": task.attempts})

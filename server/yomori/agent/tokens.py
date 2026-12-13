from datetime import datetime, time, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from yomori.models import Run, Task, TaskAttempt, TokenUse

# 무료 토큰이 다시 채워지는 때. 서버의 시각으로 잰다.
RESET_AT = time(9, 0)


def day_start(now: datetime) -> datetime:
    local = now.astimezone()
    start = local.replace(hour=RESET_AT.hour, minute=RESET_AT.minute, second=0, microsecond=0)
    return start if local >= start else start - timedelta(days=1)


def next_reset(now: datetime) -> datetime:
    return day_start(now) + timedelta(days=1)


def tokens_today(session: Session, now: datetime) -> int:
    return session.scalar(
        select(func.coalesce(func.sum(TokenUse.tokens), 0)).where(TokenUse.used_at >= day_start(now))
    )


# 작업꾼이 알리는 토큰의 종류(`usage`의 이름) → `token_use`의 칸
KINDS = {
    "input": "input_tokens", "output": "output_tokens", "cache_read": "cache_read_tokens",
    "cache_write": "cache_write_tokens", "reasoning": "reasoning_tokens",
}


def record_tokens(
    session: Session, task: Task, tokens: int, now: datetime,
    usage: dict[str, Any] | None = None, model: str | None = None,
) -> None:
    """한 번의 시도가 쓴 토큰을 적는다. 실패한 시도의 것도 적는다.

    `usage`는 작업꾼이 알린 토큰의 종류와 모델이다(`api/agent.py`의 `usage_of`가 검사한다). 없으면(예전 작업꾼,
    죽인 Hermes의 어림) 종류를 비워 둔다. 모델은 `usage`의 것, 없으면 `model`(작업꾼이 부른 모델), 그도 없으면
    작업의 모델이다. 시도의 번호는 지금 열린 시도의 것이다."""
    if tokens <= 0:
        return
    kinds = {column: usage[name] for name, column in KINDS.items()} if usage is not None else {}
    attempt = session.scalar(select(TaskAttempt.number).where(
        TaskAttempt.task_id == task.id, TaskAttempt.ended_at.is_(None),
    ).order_by(TaskAttempt.number.desc()).limit(1))
    session.add(TokenUse(
        task=task, kind=task.kind, tokens=tokens, used_at=now, attempt=attempt,
        model=(usage or {}).get("model") or model or task.model, **kinds,
    ))
    task.tokens += tokens
    if task.run_id is not None:
        run = session.get(Run, task.run_id)
        run.tokens += tokens

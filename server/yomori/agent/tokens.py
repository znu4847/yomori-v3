from datetime import datetime, time, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from yomori.models import Run, Task, TokenUse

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


def record_tokens(session: Session, task: Task, tokens: int, now: datetime) -> None:
    """한 번의 시도가 쓴 토큰을 적는다. 실패한 시도의 것도 적는다."""
    if tokens <= 0:
        return
    session.add(TokenUse(task=task, kind=task.kind, tokens=tokens, used_at=now))
    task.tokens += tokens
    if task.run_id is not None:
        run = session.get(Run, task.run_id)
        run.tokens += tokens

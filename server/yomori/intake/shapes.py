"""화면 입력의 줄을 주소가 주는 모양으로 바꾼다. `specs/api.md`의 "진행 상태"."""
from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from yomori.api.shapes import word_glosses
from yomori.intake import steps
from yomori.models import Intake, Task

RECENT_DONE = 3


def active_row(intake: Intake, paused: bool) -> dict[str, Any]:
    # "대기"는 저장하지 않는다. 큐가 멈춘 동안 진행 중인 줄을 대기로 바꿔서 준다.
    status = "대기" if paused and intake.status in steps.ACTIVE else intake.status
    return {
        "id": intake.id, "surface": intake.surface, "reading": intake.reading, "step": intake.step,
        "step_index": steps.step_index(intake.step), "status": status, "word_id": intake.word_id,
    }


def failed_row(session: Session, intake: Intake) -> dict[str, Any]:
    return {
        "id": intake.id, "surface": intake.surface, "reading": intake.reading, "step": intake.step,
        "status": intake.status, "reason": steps.failure_reason(intake), "word_id": intake.word_id,
        "can_retry": steps.can_retry(session, intake),
    }


def progress(session: Session, paused_until: datetime | None) -> dict[str, Any]:
    newest = (Intake.created_at.desc(), Intake.id.desc())
    rows = session.scalars(select(Intake).where(Intake.status.in_(steps.HOLDING)).order_by(*newest)).all()
    # 끝난 차례로 준다. 줄에는 끝난 때가 없어서 그 줄의 작업이 마지막으로 끝난 때로 본다.
    # 다시 시도해서 늦게 끝난 줄도 맨 앞에 나온다.
    finished = select(func.max(Task.finished_at)).where(Task.intake_id == Intake.id).scalar_subquery()
    done = session.scalars(select(Intake).where(
        Intake.status == "끝남", Intake.word_id.is_not(None),
    ).order_by(func.coalesce(finished, Intake.created_at).desc(), Intake.id.desc()).limit(RECENT_DONE)).all()
    glosses = word_glosses(session, [intake.word_id for intake in done])
    return {
        "active": [active_row(intake, paused_until is not None) for intake in rows if intake.status in steps.ACTIVE],
        "failed": [failed_row(session, intake) for intake in rows if intake.status == "불가"],
        "recent_done": [{
            "id": intake.id, "surface": intake.surface, "reading": intake.reading, "word_id": intake.word_id,
            "glosses": [gloss.gloss for gloss in glosses.get(intake.word_id, ())],
            # 에이전트가 쓴 뜻인가. 화면에서 넣은 표현의 뜻은 내가 쓴 것이다.
            "agent_glosses": any(gloss.written_by == "에이전트" for gloss in glosses.get(intake.word_id, ())),
        } for intake in done],
        "paused_until": paused_until.isoformat(timespec="seconds") if paused_until is not None else None,
    }

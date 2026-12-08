"""단어 추가의 주소. `specs/api.md`의 "단어 등록"과 "진행 상태"."""
import re
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends
from fastapi.responses import JSONResponse, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from yomori.agent import queue
from yomori.agent.tokens import next_reset
from yomori.config import get_settings
from yomori.db import get_session, utc_now
from yomori.intake import steps
from yomori.intake.expression import register_expression
from yomori.intake.register import Invalid, Unavailable, register
from yomori.intake.shapes import active_row, progress
from yomori.models import Intake

router = APIRouter(prefix="/api/intake")
DatabaseSession = Annotated[Session, Depends(get_session)]


def error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse({"code": code, "message": message}, status_code=status)


def paused_until(session: Session, now: datetime) -> datetime | None:
    """큐가 토큰 한도 때문에 멈췄으면 다시 도는 시각이다."""
    return next_reset(now) if queue.paused(session, get_settings(), now) else None


def find_failed(session: Session, intake_id: str) -> Intake | JSONResponse:
    if re.fullmatch(r"[0-9]+", intake_id) is None:
        return error(400, "invalid", "화면 입력의 id는 숫자여야 한다")
    # SQLite가 정수 열과 비교하므로 범위를 넘는 숫자도 조회할 수 있다.
    intake = session.scalar(select(Intake).where(Intake.id == intake_id))
    if intake is None:
        return error(404, "not_found", "그런 화면 입력이 없다")
    if intake.status != "불가":
        return error(409, "conflict", f"불가인 줄이 아니다. 지금 상태는 {intake.status}")
    return intake


@router.post("", response_model=None)
def register_word(session: DatabaseSession, body: Annotated[Any, Body()] = None) -> Any:
    now = utc_now()
    try:
        return register(session, get_settings(), body, now, paused=paused_until(session, now) is not None)
    except Invalid as exc:
        return error(400, "invalid", str(exc))
    except Unavailable as exc:
        return error(409, "conflict", str(exc))


@router.post("/expression", response_model=None)
def register_expression_route(session: DatabaseSession, body: Annotated[Any, Body()] = None) -> Any:
    now = utc_now()
    try:
        return register_expression(session, get_settings(), body, now, paused=paused_until(session, now) is not None)
    except Invalid as exc:
        return error(400, "invalid", str(exc))
    except Unavailable as exc:
        return error(409, "conflict", str(exc))


@router.get("")
def intake_progress(session: DatabaseSession) -> dict[str, Any]:
    return progress(session, paused_until(session, utc_now()))


@router.post("/{id}/retry", response_model=None)
def retry_intake(id: str, session: DatabaseSession) -> Any:
    intake = find_failed(session, id)
    if isinstance(intake, JSONResponse):
        return intake
    if not steps.can_retry(session, intake):
        return error(409, "conflict", "다시 돌릴 단계가 없다")
    now = utc_now()
    steps.retry(session, intake, now)
    session.commit()
    return active_row(intake, paused_until(session, now) is not None)


@router.delete("/{id}", status_code=204, response_model=None)
def dismiss_intake(id: str, session: DatabaseSession) -> Response:
    intake = find_failed(session, id)
    if isinstance(intake, JSONResponse):
        return intake
    steps.dismiss(session, intake)
    session.commit()
    return Response(status_code=204)

from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from yomori.agent import queue
from yomori.agent.tokens import RESET_AT, tokens_today
from yomori.config import get_settings
from yomori.db import get_session, utc_now

router = APIRouter(prefix="/api")
AnyBody = Annotated[Any, Body()]


def respond(outcome: queue.Outcome) -> JSONResponse:
    return JSONResponse(outcome.body, status_code=outcome.status)


def invalid(message: str) -> JSONResponse:
    return JSONResponse({"code": "invalid", "message": message}, status_code=400)


def is_count(value: Any) -> bool:
    return type(value) is int and value >= 0


def model_of(body: dict[str, Any]) -> str | None | bool:
    """v3 실험실: 작업꾼이 실제로 부른 모델(`model`). 없으면 None, 문자열이 아니면 False다."""
    value = body.get("model")
    if value is None:
        return None
    if not isinstance(value, str) or len(value) > 200:
        return False
    return value.strip() or None


@router.post("/agent/tasks/claim", response_model=None)
def claim_task(session: Annotated[Session, Depends(get_session)], body: AnyBody = None) -> Any:
    # 받는 것이 없어도 된다. `kinds`를 주면 그 종류의 작업만 받는다.
    if body is not None and not isinstance(body, dict):
        return invalid("받는 것은 객체다")
    kinds = (body or {}).get("kinds")
    if kinds is not None and not (isinstance(kinds, list) and all(isinstance(kind, str) for kind in kinds)):
        return invalid("kinds는 작업 이름의 목록이다")
    return queue.claim(session, get_settings(), utc_now(), kinds)


@router.post("/agent/tasks/{id}/result", response_model=None)
def task_result(id: int, session: Annotated[Session, Depends(get_session)], body: AnyBody = None) -> JSONResponse:
    if not isinstance(body, dict) or "output" not in body or not is_count(body.get("tokens", 0)):
        return invalid("output과 0 이상의 정수 tokens가 있어야 한다")
    if (model := model_of(body)) is False:
        return invalid("model은 문자열이다")
    return respond(queue.result(session, id, body["output"], body.get("tokens", 0), utc_now(), model))


@router.post("/agent/tasks/{id}/fail", response_model=None)
def task_fail(id: int, session: Annotated[Session, Depends(get_session)], body: AnyBody = None) -> JSONResponse:
    if (
        not isinstance(body, dict) or not isinstance(body.get("reason"), str)
        or not is_count(body.get("tokens", 0)) or not isinstance(body.get("retry", False), bool)
        or not isinstance(body.get("estimated", False), bool)
    ):
        return invalid("reason과 0 이상의 정수 tokens, 참거짓 retry(와 estimated)가 있어야 한다")
    if (model := model_of(body)) is False:
        return invalid("model은 문자열이다")
    return respond(queue.fail(
        session, id, body["reason"], body.get("tokens", 0), body.get("retry", False), utc_now(), model,
        body.get("estimated", False),
    ))


@router.get("/status")
def status(request: Request, session: Annotated[Session, Depends(get_session)]) -> dict[str, Any]:
    settings = get_settings()
    now = utc_now()
    return {
        "tokens_today": tokens_today(session, now),
        "token_limit": settings.token_limit,
        "token_pause_at": settings.token_pause_at,
        "resets_at": RESET_AT.strftime("%H:%M"),
        "queue_length": queue.queue_length(session),
        "paused": queue.paused(session, settings, now),
        # 공개 데모. 화면은 이것을 보고 쓰기 조작을 숨긴다
        "read_only": getattr(request.app.state, "read_only", False),
    }

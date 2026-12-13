from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from yomori.agent import prompts, queue
from yomori.agent.tokens import KINDS, RESET_AT, tokens_today
from yomori.config import get_settings
from yomori.db import get_session, utc_now

router = APIRouter(prefix="/api")
AnyBody = Annotated[Any, Body()]
MAX_COUNT = 1 << 53
USAGE_SHAPE = "usage는 0 이상의 정수 input, output, cache_read, cache_write, reasoning과 문자열 model을 담은 객체다"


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


def usage_of(body: dict[str, Any]) -> dict[str, Any] | None | bool:
    """작업꾼이 알린 토큰의 종류와 모델(`usage`). 없으면 None, 모양이 틀리면 False다.
    종류(`tokens.KINDS`)는 모두 0 이상의 정수이고, 모델은 문자열이거나 없다."""
    value = body.get("usage")
    if value is None:
        return None
    # 위로도 막는다: SQLite의 정수(64비트)를 넘는 값은 넣다가 500이 된다
    if not isinstance(value, dict) or not all(
        is_count(count := value.get(name)) and count < MAX_COUNT for name in KINDS
    ):
        return False
    model = model_of(value)
    if model is False:
        return False
    return {**{name: value[name] for name in KINDS}, "model": model}


@router.post("/agent/tasks/claim", response_model=None)
def claim_task(session: Annotated[Session, Depends(get_session)], body: AnyBody = None) -> Any:
    # 받는 것이 없어도 된다. `kinds`를 주면 그 종류의 작업만 받는다.
    if body is not None and not isinstance(body, dict):
        return invalid("받는 것은 객체다")
    kinds = (body or {}).get("kinds")
    if kinds is not None and not (isinstance(kinds, list) and all(isinstance(kind, str) for kind in kinds)):
        return invalid("kinds는 작업 이름의 목록이다")
    settings = get_settings()
    return only_allowed_models(queue.claim(session, settings, utc_now(), kinds), settings.allowed_models)


def only_allowed_models(answer: dict[str, Any], allowed: tuple[str, ...]) -> dict[str, Any]:
    """관문 아래의 사용자 인스턴스: 작업꾼에게 허용 목록 안의 모델로만 작업을 내준다. 목록이 비면 그대로 둔다.

    - 넣기에 정한 모델이 목록 밖이면 목록의 모델로 바꾸어 내준다. 공급자는 늘 기본값(없음)이다
    - 정한 모델이 없고 그 종류의 기본 모델(코드의 값)이 목록 안이면 모델을 비워 둔다. 작업꾼은 기본 모델로 부르고,
      Hermes가 잇달아 실패하면 내려가는 작업꾼의 안전장치가 그대로 돈다(모델을 정해 주면 그 실패를 세지 않는다).
      관문은 작업꾼의 환경에서 모델을 바꾸는 변수(`YOMORI_HERMES_*MODEL`)를 빼고, 운영자가 관문에 정한
      `YOMORI_HERMES_MODEL`(luna 자리)만 넘긴다
    - 기본 모델이 목록 밖이면 목록의 모델을 정해 준다"""
    task = answer.get("task")
    if not allowed or task is None:
        return answer
    chosen = task.get("model")
    if chosen is None and prompts.MODELS.get(task["kind"], prompts.MODEL) in allowed:
        return {**answer, "task": {**task, "provider": None}}
    if chosen not in allowed:
        chosen = prompts.MODEL if prompts.MODEL in allowed else allowed[0]
    return {**answer, "task": {**task, "model": chosen, "provider": None}}


@router.post("/agent/tasks/{id}/result", response_model=None)
def task_result(id: int, session: Annotated[Session, Depends(get_session)], body: AnyBody = None) -> JSONResponse:
    if not isinstance(body, dict) or "output" not in body or not is_count(body.get("tokens", 0)):
        return invalid("output과 0 이상의 정수 tokens가 있어야 한다")
    if (model := model_of(body)) is False:
        return invalid("model은 문자열이다")
    if (usage := usage_of(body)) is False:
        return invalid(USAGE_SHAPE)
    return respond(queue.result(session, id, body["output"], body.get("tokens", 0), utc_now(), model, usage))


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
    if (usage := usage_of(body)) is False:
        return invalid(USAGE_SHAPE)
    return respond(queue.fail(
        session, id, body["reason"], body.get("tokens", 0), body.get("retry", False), utc_now(), model,
        body.get("estimated", False), usage,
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

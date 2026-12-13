"""v3 에이전트 흐름의 주소. 본체는 `yomori/trace.py`다.

- `GET /api/imports/{id}/tasks`: 넣기(`run`)의 작업 목록. 에이전트를 한 번 부르는 작업 하나가 한 줄
- `GET /api/tasks/{id}/events?after=n`: 작업 하나의 흐름에서 seq가 n보다 큰 줄
- `POST /api/agent/tasks/{id}/events`: 작업꾼이 올리는 기록(지시문과 Hermes의 메시지)
"""
from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from yomori import trace
from yomori.db import get_session, utc_now
from yomori.models import Run

router = APIRouter(prefix="/api")
AnyBody = Annotated[Any, Body()]
TEXT_FIELDS = ("key", "text", "call_id", "tool", "message")


def error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse({"code": code, "message": message}, status_code=status)


@router.get("/imports/{id}/tasks", response_model=None)
def import_tasks(id: int, session: Annotated[Session, Depends(get_session)]) -> Any:
    if session.get(Run, id) is None:
        return error(404, "not_found", "그런 넣기가 없습니다")
    return {"items": trace.run_tasks(session, id, utc_now())}


@router.get("/tasks/{id}/events", response_model=None)
def task_events(id: int, session: Annotated[Session, Depends(get_session)], after: int = 0) -> Any:
    status, body = trace.events_page(session, id, max(after, 0), utc_now())
    return JSONResponse(body, status_code=status)


MAX_AT = 253402300800  # 10000-01-01T00:00:00Z


def bad_event(event: Any) -> bool:
    if not isinstance(event, dict) or event.get("type") not in trace.WORKER_TYPES:
        return True
    if not isinstance(event.get("key"), str) or not event["key"]:
        return True
    if any(event.get(name) is not None and not isinstance(event[name], str) for name in TEXT_FIELDS):
        return True
    tokens, at = event.get("tokens"), event.get("at")
    if tokens is not None and (type(tokens) is not int or tokens < 0):
        return True
    if at is None:
        return False
    # 초 단위 유닉스 시각만(밀리초를 잘못 주면 datetime으로 바꾸다 500이 난다)
    return isinstance(at, bool) or not isinstance(at, (int, float)) or not 0 <= at < MAX_AT


@router.post("/agent/tasks/{id}/events", response_model=None)
def add_events(id: int, session: Annotated[Session, Depends(get_session)], body: AnyBody = None) -> JSONResponse:
    if (
        not isinstance(body, dict) or type(body.get("attempt")) is not int
        or not isinstance(body.get("events"), list) or any(bad_event(event) for event in body["events"])
    ):
        return error(400, "invalid", "attempt(정수)와 events(key, type이 있는 기록의 목록)가 있어야 한다")
    status, answer = trace.add_events(session, id, body["attempt"], body["events"], utc_now())
    return JSONResponse(answer, status_code=status)

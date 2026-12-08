"""추천받기의 주소. `specs/api.md`의 "추천"."""
import re
from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from yomori.api.intake import paused_until
from yomori.config import get_settings
from yomori.db import get_session, utc_now
from yomori.intake.register import Invalid as RegisterInvalid, Unavailable
from yomori.models import RecommendationItem
from yomori.recommend.build import Invalid, Missing, ask, read_body, read_query
from yomori.recommend.register import AlreadyRegistered, register_item
from yomori.recommend.shapes import items_view, seeds_view

router = APIRouter(prefix="/api/recommendations")
DatabaseSession = Annotated[Session, Depends(get_session)]


def error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse({"code": code, "message": message}, status_code=status)


@router.get("", response_model=None)
def recommendations(session: DatabaseSession, seeds: str = "") -> Any:
    try:
        return seeds_view(session, read_query(seeds), paused_until(session, utc_now()))
    except Invalid as exc:
        return error(400, "invalid", str(exc))
    except Missing as exc:
        return error(404, "not_found", str(exc))


@router.post("", response_model=None)
def recommend(session: DatabaseSession, body: Annotated[Any, Body()] = None) -> Any:
    now = utc_now()
    try:
        seeds = read_body(body)
        ask(session, seeds, now)
        session.commit()
        return seeds_view(session, seeds, paused_until(session, now))
    except Invalid as exc:
        return error(400, "invalid", str(exc))
    except Missing as exc:
        return error(404, "not_found", str(exc))


@router.post("/items/{id}/register", response_model=None)
def register_recommended(id: str, session: DatabaseSession) -> Any:
    if re.fullmatch(r"[0-9]+", id) is None:
        return error(400, "invalid", "추천의 id는 숫자여야 한다")
    # SQLite가 정수 열과 비교하므로 범위를 넘는 숫자도 조회할 수 있다.
    item = session.scalar(select(RecommendationItem).where(RecommendationItem.id == id))
    if item is None:
        return error(404, "not_found", "그런 추천이 없다")
    now = utc_now()
    paused = paused_until(session, now) is not None
    try:
        answer = register_item(session, get_settings(), item, now, paused=paused)
    except AlreadyRegistered as exc:
        return error(409, "conflict", str(exc))
    except RegisterInvalid as exc:
        return error(400, "invalid", str(exc))
    except Unavailable as exc:
        return error(409, "conflict", str(exc))
    session.refresh(item)
    return {**answer, "item": items_view(session, [item], paused)[0]}

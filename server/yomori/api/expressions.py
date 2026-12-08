"""표현만 모아 보는 고르는 곳의 주소. `specs/api.md`의 "표현 목록"."""
from collections import defaultdict
from typing import Annotated, Any

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from yomori.api.shapes import word_cards
from yomori.db import get_session
from yomori.models import Category, Word, WordCategory
from yomori.values import EXPRESSION_SOURCES

router = APIRouter(prefix="/api")
DatabaseSession = Annotated[Session, Depends(get_session)]


@router.get("/expressions")
def list_expressions(session: DatabaseSession) -> dict[str, Any]:
    """표현을 카테고리별로 묶는다. 카테고리는 내가 부여한 것(표현 노트의 파일 이름, 화면에서 고른 것)이다.

    에이전트가 부여한 카테고리로는 묶지 않는다. 내가 부여한 카테고리가 없는 표현은 맨 뒤의 "분류 없음"이다.
    카테고리가 여럿이면 그 묶음마다 나온다. 묶음 안은 넣은 차례다.
    """
    words = list(session.scalars(select(Word).where(Word.source.in_(EXPRESSION_SOURCES)).order_by(Word.id)))
    ids = [word.id for word in words]
    links: dict[int, list[int]] = defaultdict(list)
    names: dict[int, str] = {}
    if ids:
        rows = session.execute(
            select(WordCategory.word_id, Category.id, Category.name).join(Category)
            .where(WordCategory.word_id.in_(ids), WordCategory.assigned_by == "나")
        )
        for word_id, category_id, name in rows:
            links[word_id].append(category_id)
            names[category_id] = name
    grouped: dict[int | None, list[Word]] = defaultdict(list)
    for word in words:
        for category_id in links.get(word.id) or [None]:
            grouped[category_id].append(word)
    order = sorted((key for key in grouped if key is not None), key=lambda key: (names[key], key))
    if None in grouped:
        order.append(None)
    groups = [{
        "category": {"id": key, "name": names[key]} if key is not None else None,
        "items": word_cards(session, grouped[key]),
    } for key in order]
    # 칸은 표기마다 하나다(읽기가 여럿이면 한 칸). 모두 셀 때도 칸으로 센다.
    return {"total": len({word.surface for word in words}), "groups": groups}

"""카테고리 목록과 상세, 카테고리 추가, 추천된 카테고리를 추가하고 버리는 주소. `specs/api.md`의 "카테고리"다."""
import re
from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends
from fastapi.responses import JSONResponse, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from yomori.agent.categorize import SUGGESTION_SHOWN_FROM, clean_name, example_count
from yomori.api.shapes import category_items, word_cards
from yomori.db import get_session
from yomori.importer.readings import hiragana
from yomori.models import Category, SuggestedCategory, Word, WordCategory

router = APIRouter(prefix="/api")
DatabaseSession = Annotated[Session, Depends(get_session)]


def _error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"code": code, "message": message})


def _find(session: Session, model: type, row_id: str, missing: str) -> Any:
    """id로 줄 하나를 찾는다. 없거나 숫자가 아니면 오류의 응답을 돌려준다."""
    if re.fullmatch(r"[+-]?[0-9]+", row_id) is None:
        return _error(400, "invalid", "id는 숫자여야 한다")
    # SQLite가 정수 열과 비교하므로 범위를 넘는 숫자도 조회할 수 있다.
    row = session.scalar(select(model).where(model.id == row_id))
    return row if row is not None else _error(404, "not_found", missing)


def _item(session: Session, category: Category) -> dict:
    word_count = session.scalar(
        select(func.count()).select_from(WordCategory).where(WordCategory.category_id == category.id)
    )
    return {"id": category.id, "name": category.name, "word_count": word_count}


@router.get("/categories")
def list_categories(session: DatabaseSession):
    suggestions = session.scalars(
        select(SuggestedCategory).where(SuggestedCategory.status == "대기").order_by(SuggestedCategory.id)
    )
    return {
        "items": sorted(category_items(session), key=lambda item: item["name"]),
        "suggestions": [
            {
                "id": suggestion.id, "name": suggestion.name,
                "examples": list(dict.fromkeys(example["surface"] for example in suggestion.examples)),
            }
            # 근거가 된 단어가 적은 추천은 보이지 않는다. 뒤의 묶음이 같은 이름을 대어 근거가 늘면 보인다.
            for suggestion in suggestions if example_count(suggestion) >= SUGGESTION_SHOWN_FROM
        ],
    }


@router.post("/categories", status_code=201)
def add_category(session: DatabaseSession, body: Annotated[Any, Body()] = None):
    if not isinstance(body, dict) or not isinstance(body.get("name"), str):
        return _error(400, "invalid", "name이 있어야 한다")
    name = clean_name(body["name"])
    if not name:
        return _error(400, "invalid", "이름이 비어 있다")
    if session.scalar(select(Category).where(Category.name == name)) is not None:
        return _error(409, "conflict", "같은 이름이 있다")

    category = Category(name=name)
    session.add(category)
    # 같은 이름의 추천이 기다리고 있으면 추가한 것으로 친다. 내가 직접 더한 것이라 근거가 된 단어는 붙이지 않는다.
    suggestion = session.scalar(select(SuggestedCategory).where(
        SuggestedCategory.name == name, SuggestedCategory.status == "대기",
    ))
    if suggestion is not None:
        suggestion.status = "추가함"
    session.commit()
    return {"id": category.id, "name": category.name, "word_count": 0}


@router.get("/categories/{id}")
def category_detail(id: str, session: DatabaseSession):
    category = _find(session, Category, id, "그런 카테고리가 없다")
    if isinstance(category, JSONResponse):
        return category
    words = session.scalars(select(Word).join(WordCategory).where(WordCategory.category_id == category.id)).all()
    # 읽기의 가나 순이다. 가타카나는 히라가나로 맞춰 놓고 본다.
    words.sort(key=lambda word: (hiragana(word.reading), word.surface, word.id))
    return {
        "id": category.id, "name": category.name, "word_count": len(words),
        "words": word_cards(session, words),
    }


@router.post("/category-suggestions/{id}/accept")
def accept_suggestion(id: str, session: DatabaseSession):
    suggestion = _find(session, SuggestedCategory, id, "그런 추천이 없다")
    if isinstance(suggestion, JSONResponse):
        return suggestion
    if suggestion.status != "대기":
        return _error(409, "conflict", f"기다리는 추천이 아니다. 지금 상태는 {suggestion.status}")

    category = session.scalar(select(Category).where(Category.name == suggestion.name))
    if category is None:
        category = Category(name=suggestion.name)
        session.add(category)
        session.flush()
    # 근거가 된 단어를 그 자리에서 붙인다. 그 사이에 지워진 단어는 건너뛴다.
    word_ids = list(dict.fromkeys(example["word"] for example in suggestion.examples))
    existing = set(session.scalars(select(Word.id).where(Word.id.in_(word_ids))))
    linked = set(session.scalars(select(WordCategory.word_id).where(WordCategory.category_id == category.id)))
    session.add_all(
        WordCategory(word_id=word_id, category_id=category.id, assigned_by="에이전트")
        for word_id in word_ids if word_id in existing and word_id not in linked
    )
    suggestion.status = "추가함"
    session.flush()
    item = _item(session, category)
    session.commit()
    return item


@router.post("/category-suggestions/{id}/reject", status_code=204)
def reject_suggestion(id: str, session: DatabaseSession):
    suggestion = _find(session, SuggestedCategory, id, "그런 추천이 없다")
    if isinstance(suggestion, JSONResponse):
        return suggestion
    if suggestion.status != "대기":
        return _error(409, "conflict", f"기다리는 추천이 아니다. 지금 상태는 {suggestion.status}")
    suggestion.status = "버림"
    session.commit()
    return Response(status_code=204)

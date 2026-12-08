import random
from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from yomori.db import get_session
from yomori.models import Kanji, Word

router = APIRouter(prefix="/api")
DatabaseSession = Annotated[Session, Depends(get_session)]

# 시험에서 씨앗을 준 것으로 바꿔 끼운다.
rng = random.Random()

KINDS = {
    "kanji": (Kanji, Kanji.status == "등록", Kanji.char),
    "word": (Word, Word.agent_done.is_(True), Word.id),
}


def _error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"code": code, "message": message})


def _shape(kind: str, item: Kanji | Word) -> dict:
    if kind == "kanji":
        return {"kind": "kanji", "char": item.char}
    return {"kind": "word", "id": item.id, "surface": item.surface}


def _parse_exclude(exclude: str) -> tuple[str, str] | None:
    kind, _, key = exclude.partition(":")
    if kind == "kanji" and len(key) == 1:
        return kind, key
    # 숫자는 글자 그대로 견준다. SQLite가 정수 열과 비교하므로 범위를 넘는 숫자도 물을 수 있다.
    if kind == "word" and key.isascii() and key.isdigit():
        return kind, key
    return None


@router.get("/random")
def random_item(session: DatabaseSession, exclude: str | None = None):
    excluded = None
    if exclude is not None:
        excluded = _parse_exclude(exclude)
        if excluded is None:
            return _error(400, "invalid", "exclude는 kanji:글자나 word:숫자여야 한다")

    queries, counts = {}, {}
    for kind, (model, pickable, key) in KINDS.items():
        queries[kind] = select(model).where(pickable)
        if excluded and excluded[0] == kind:
            queries[kind] = queries[kind].where(key != excluded[1])
        counts[kind] = session.scalar(select(func.count()).select_from(queries[kind].subquery()))

    kinds = [kind for kind, count in counts.items() if count]
    if not kinds:
        # 뽑을 것이 지금 열린 것 하나뿐이면 그것을 준다.
        if excluded:
            model, pickable, key = KINDS[excluded[0]]
            only = session.scalar(select(model).where(pickable, key == excluded[1]))
            if only is not None:
                return _shape(excluded[0], only)
        return _error(404, "not_found", "뽑을 한자나 단어가 없다")

    kind = rng.choice(kinds)
    model = KINDS[kind][0]
    item = session.scalar(queries[kind].order_by(model.id).offset(rng.randrange(counts[kind])).limit(1))
    return _shape(kind, item)

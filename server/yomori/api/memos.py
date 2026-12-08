from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from yomori.api.shapes import kanji_cards, word_cards
from yomori.db import get_session
from yomori.models import Kanji, Memo, MemoLink, Word

router = APIRouter(prefix="/api")


@router.get("/memos/{slug}", response_model=None)
def memo_detail(slug: str, session: Annotated[Session, Depends(get_session)]):
    memo = session.scalar(select(Memo).where(Memo.slug == slug))
    # 단어 자료뿐인 메모는 단어로 옮겨졌고 화면에 메모로 나오지 않는다.
    if memo is None or memo.kind == "단어 자료":
        return JSONResponse(status_code=404, content={"code": "not_found", "message": "그런 메모가 없다"})

    # 카드의 링크로 이어진 것과 "다루는 것"으로 이어진 것을 함께 준다. 이어진 순서다.
    kanji = list(dict.fromkeys(session.scalars(
        select(Kanji).join(MemoLink, MemoLink.kanji_id == Kanji.id)
        .where(MemoLink.memo_id == memo.id).order_by(MemoLink.id)
    )))
    words = list(dict.fromkeys(session.scalars(
        select(Word).join(MemoLink, MemoLink.word_id == Word.id)
        .where(MemoLink.memo_id == memo.id).order_by(MemoLink.id)
    )))
    return {
        "slug": memo.slug,
        "kind": memo.kind,
        "body": memo.body or None,
        "original": memo.original,
        "additions": memo.additions or [],
        "covers": {"kanji": kanji_cards(session, kanji), "words": word_cards(session, words)},
    }

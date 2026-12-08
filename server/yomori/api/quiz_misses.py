"""퀴즈의 기록. 유형마다 단어마다 푼 수와 맞힌 수, 틀린 문제의 이력, 복습 상태."""
from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends
from fastapi.responses import JSONResponse, Response
from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from yomori.api.quiz_review import record as record_review
from yomori.api.shapes import word_cards
from yomori.db import get_session
from yomori.models import QuizMiss, QuizTally, Word
from yomori.values import QUIZ_TYPE

router = APIRouter(prefix="/quiz")
DatabaseSession = Annotated[Session, Depends(get_session)]


def _error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"code": code, "message": message})


def _is_id(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _lines(session: Session) -> dict[int, dict]:
    """이력의 줄. 단어마다 하나이고 마지막에 틀린 것이 앞이다. 다시 맞히지 않은 틀린 답이 있는 단어만 든다.

    `count`는 다시 맞힌 것까지 그 단어를 틀린 횟수다. `type`, `picked`, `at`은 다시 맞히지 않은 것 가운데 마지막 것이다.
    """
    rows: dict[int, dict] = {}
    counts: dict[int, int] = {}
    for miss in session.scalars(select(QuizMiss).order_by(QuizMiss.id.desc())):
        counts[miss.word_id] = counts.get(miss.word_id, 0) + 1
        if not miss.cleared and miss.word_id not in rows:
            rows[miss.word_id] = {"type": miss.type, "picked": miss.picked, "at": miss.created_at}
    return {word_id: {"count": counts[word_id], **row} for word_id, row in rows.items()}


def retry_lines(session: Session) -> list[tuple[int, str]]:
    """틀린 문제만 다시 풀 때 낼 것. 이력의 단어와 그 단어를 마지막에 틀린 유형이다."""
    return [(word_id, row["type"]) for word_id, row in _lines(session).items()]


@router.get("/misses")
def misses(session: DatabaseSession):
    """단어마다 한 줄. 마지막에 틀린 것이 위다. 다시 맞힌 단어는 내려간다."""
    rows = _lines(session)
    words = {word.id: word for word in session.scalars(select(Word).where(Word.id.in_(rows)))} if rows else {}
    cards = word_cards(session, [words[word_id] for word_id in rows], merge=False)
    return {"items": [{"word": card, **row} for card, row in zip(cards, rows.values())]}


@router.get("/tally")
def tally(session: DatabaseSession):
    """유형마다 푼 수와 맞힌 수."""
    found = {kind: {"asked": 0, "right": 0} for kind in QUIZ_TYPE}
    for kind, asked, right in session.execute(
        select(QuizTally.type, func.sum(QuizTally.asked), func.sum(QuizTally.right)).group_by(QuizTally.type)
    ):
        found[kind] = {"asked": asked or 0, "right": right or 0}
    return {"types": found}


@router.post("/answers", status_code=204, response_model=None)
def add_answer(session: DatabaseSession, body: Annotated[Any, Body()] = None):
    """푼 문제 하나. 푼 수와 맞힌 수를 센다. 틀렸으면 이력에 남기고, 맞혔으면 그 단어의 그 유형의 틀린 답을 내린다.

    그 단어의 복습 상태(유형을 가리지 않는다)도 고친다.
    """
    if not isinstance(body, dict):
        return _error(400, "invalid", "받는 것은 객체다")
    word_id, kind, picked, right = body.get("word_id"), body.get("type"), body.get("picked"), body.get("right")
    if not _is_id(word_id):
        return _error(400, "invalid", "word_id는 단어의 id다")
    if kind not in QUIZ_TYPE:
        return _error(400, "invalid", "type은 " + ", ".join(QUIZ_TYPE) + " 가운데 하나다")
    if not isinstance(right, bool):
        return _error(400, "invalid", "right는 맞혔는가다")
    if not isinstance(picked, str) or not picked.strip():
        return _error(400, "invalid", "picked는 고른 보기의 글자다")
    # 범위를 넘는 숫자는 글자로 견준다. SQLite가 정수 열과 비교한다.
    if session.scalar(select(Word.id).where(Word.id == str(word_id))) is None:
        return _error(404, "not_found", "그런 단어가 없다")
    row = session.scalar(select(QuizTally).where(QuizTally.word_id == word_id, QuizTally.type == kind))
    if row is None:
        row = QuizTally(word_id=word_id, type=kind, asked=0, right=0)
        session.add(row)
    row.asked += 1
    if right:
        row.right += 1
        session.execute(
            update(QuizMiss).where(QuizMiss.word_id == word_id, QuizMiss.type == kind, QuizMiss.cleared.is_(False))
            .values(cleared=True)
        )
    else:
        session.add(QuizMiss(word_id=word_id, type=kind, picked=picked.strip()))
    record_review(session, word_id, right)
    session.commit()
    return Response(status_code=204)


@router.delete("/misses/{word_id}", status_code=204, response_model=None)
def forget(word_id: int, session: DatabaseSession):
    """그 단어의 줄을 지운다. 틀린 것이 몇 번이든 함께 지운다. 이력에 없는 단어여도 오류가 아니다."""
    session.execute(delete(QuizMiss).where(QuizMiss.word_id == str(word_id)))
    session.commit()
    return Response(status_code=204)

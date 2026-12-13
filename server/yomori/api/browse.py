import re
from collections import defaultdict
from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse, Response
from sqlalchemy import Integer, case, cast, func, or_, select
from sqlalchemy.orm import Session, contains_eager
from sqlalchemy.sql import ColumnElement

from yomori import values
from yomori import review
from yomori.api.kanji_relations import kanji_relations
from yomori.api.kanji_sounds import kanji_sounds
from yomori.api.outside import outside_rows
from yomori.api.shapes import kanji_cards, word_cards, word_glosses, word_kanji_links
from yomori.agent.queue import paused
from yomori.config import get_settings
from yomori.db import get_session, utc_now
from yomori.importer.expressions import similar_key
from yomori.models import (
    Category, Example, Intake, Kanji, KanjiReading, Memo, MemoLink, ReviewState, Task, Word, WordCategory,
    WordKanji, WordRelation,
)

router = APIRouter(prefix="/api")


def open_fixes(session: Session, target) -> list[dict]:
    from yomori.api.fixes import open_fixes as shapes
    return shapes(session, target)


DatabaseSession = Annotated[Session, Depends(get_session)]

book_number = case((Kanji.status == "등록", cast(func.nullif(Kanji.book_id, ""), Integer)))
kanji_order = (Kanji.status == "임시", book_number.asc().nulls_last(), Kanji.id)
KATAKANA_TO_HIRAGANA = str.maketrans(
    {code: code - 0x60 for code in range(ord("ァ"), ord("ヶ") + 1)}
    | {ord("ヽ"): "ゝ", ord("ヾ"): "ゞ"}
)


def _error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"code": code, "message": message})


def _find_kanji(session: Session, char: str) -> Kanji | JSONResponse:
    if len(char) != 1:
        return _error(400, "invalid", "한자는 한 글자여야 합니다")
    kanji = session.scalar(select(Kanji).where(Kanji.char == char))
    if kanji is None:
        return _error(404, "not_found", "그런 한자가 없습니다")
    return kanji


def _find_word(session: Session, word_id: str) -> Word | JSONResponse:
    if re.fullmatch(r"[+-]?[0-9]+", word_id) is None:
        return _error(400, "invalid", "단어 id는 숫자여야 합니다")
    # SQLite가 정수 열과 비교하므로 범위를 넘는 숫자도 조회할 수 있다.
    word = session.scalar(select(Word).where(Word.id == word_id))
    if word is None:
        return _error(404, "not_found", "그런 단어가 없습니다")
    return word


def _same_on(session: Session, kanji_id: int, on: list[str]) -> list[dict]:
    if not on:
        return []

    matches = session.execute(
        select(Kanji, KanjiReading.reading).join(KanjiReading).where(
            Kanji.id != kanji_id, KanjiReading.kind == "음", KanjiReading.reading.in_(on),
        ).order_by(*kanji_order)
    ).all()
    cards = kanji_cards(session, [kanji for kanji, _ in matches])
    by_reading = defaultdict(list)
    for (_, reading), card in zip(matches, cards, strict=True):
        by_reading[reading].append(card)
    return [{"reading": reading, "kanji": by_reading[reading]} for reading in on if reading in by_reading]


def _filled_by(readings) -> str | None:
    """옮겨 적지 않고 채운 읽기의 출처. 사전과 에이전트가 섞여 있으면 에이전트다. 없으면 None이다."""
    found = {item.written_by for item in readings} - {"옮겨 적음"}
    return "에이전트" if "에이전트" in found else next(iter(found), None)


# 한자의 뜻과 음훈을 채우는 작업. 화면은 이것이 대기나 진행 중일 때만 그 칸에 "처리 중"을 보인다.
KANJI_INFO_TASKS = {"meaning": "kanji_meaning", "readings": "kanji_readings"}
# v3 방식 C의 한자 에이전트는 한 작업이 둘을 다 채운다. 무엇을 채우는지는 입력의 `fill`에 있다.
KANJI_AGENT_FILL = {"meaning": "뜻", "readings": "음훈"}


def _kanji_processing(session: Session, char: str) -> dict[str, bool]:
    """그 한자의 뜻과 음훈 작업이 대기나 진행 중인가. 작업의 `target["kanji"]`에 그 글자가 든 것을 본다.

    음훈 작업은 설정(`provisional_readings`)이 꺼져 있으면 큐가 내주지 않고 남겨 둔다. 그동안은 처리 중으로 치지 않는다.
    """
    kinds = [kind for key, kind in KANJI_INFO_TASKS.items() if key != "readings" or get_settings().provisional_readings]
    rows = session.execute(
        select(Task.kind, Task.target, Task.input)
        .where(Task.kind.in_([*kinds, "kanji_agent"]), Task.status.in_(("대기", "진행 중")))
    ).all()
    busy: set[str] = set()
    for kind, target, given in rows:
        if char not in (target or {}).get("kanji", ()):
            continue
        if kind == "kanji_agent":
            fill = (given or {}).get("fill", ())
            busy.update(KANJI_INFO_TASKS[key] for key, name in KANJI_AGENT_FILL.items() if name in fill)
        else:
            busy.add(kind)
    return {key: kind in busy for key, kind in KANJI_INFO_TASKS.items()}


@router.get("/kanji")
def list_kanji(session: DatabaseSession):
    kanji = session.scalars(select(Kanji).order_by(*kanji_order)).all()
    return {"items": kanji_cards(session, kanji)}


@router.get("/kanji/{char}")
def kanji_detail(char: str, session: DatabaseSession):
    kanji = _find_kanji(session, char)
    if isinstance(kanji, JSONResponse):
        return kanji

    registered = kanji.status == "등록"
    # 임시 한자에도 읽기가 있을 수 있다. 상용한자표에서 옮기거나 에이전트가 고른 것이다(35).
    readings = session.scalars(
        select(KanjiReading).where(KanjiReading.kanji_id == kanji.id).order_by(KanjiReading.id)
    ).all()
    on = [item.reading for item in readings if item.kind == "음"]
    kun = [{"surface": item.surface, "reading": item.reading} for item in readings if item.kind == "훈"]

    words = session.execute(
        select(Word, WordKanji.reading_type, WordKanji.card_order)
        .join(WordKanji).where(WordKanji.kanji_id == kanji.id)
    ).all()
    words = sorted(words, key=lambda row: (
        row.card_order is None,
        row.card_order or 0,
        row.Word.reading.translate(KATAKANA_TO_HIRAGANA) if row.card_order is None else "",
        row.Word.id,
    ))
    by_type = defaultdict(dict)
    for word, reading_type, _ in words:
        by_type[reading_type].setdefault(word.id, word)

    return {
        "char": kanji.char,
        "book_id": (kanji.book_id or None) if registered else None,
        "meaning": kanji.meaning or None,
        "status": kanji.status,
        "needs_review": kanji.needs_review,
        "review_note": kanji.review_note,
        "fixes": open_fixes(session, kanji),
        "on": on,
        "kun": kun,
        "readings_filled_by": _filled_by(readings),
        "processing": _kanji_processing(session, kanji.char),
        "word_count": len({word.id for word, _, _ in words}),
        "groups": [
            {"reading_type": kind, "words": word_cards(session, list(by_type[kind].values()))}
            for kind in values.WORD_KANJI_READING_TYPE if kind in by_type
        ],
        "same_on": _same_on(session, kanji.id, on),
        **kanji_relations(session, kanji.char, kanji_order),
        **kanji_sounds(session, kanji.char, kanji_order),
    }


def _processing(session: Session, word: Word) -> dict | None:
    if word.agent_done:
        return None
    # 끝난 화면 입력은 보지 않는다. 그 뒤에 넣기가 다시 올린 작업을 기다리는 단어일 수 있다.
    intake = session.scalar(
        select(Intake).where(Intake.word_id == word.id, Intake.status != "끝남")
        .order_by(Intake.created_at.desc(), Intake.id.desc()).limit(1)
    )
    if intake is None:
        return {"step": None, "step_index": 0, "status": "진행 중"}
    step_index = values.INTAKE_STEP.index(intake.step) + 1 if intake.step else 0
    # 진행 상태(`GET /api/intake`)와 같게, 큐가 토큰 한도로 멈춘 동안은 대기로 준다.
    status = "대기" if intake.status == "진행 중" and paused(session, get_settings(), utc_now()) else intake.status
    return {"step": intake.step, "step_index": step_index, "status": status}


def _examples(session: Session, word_id: int) -> list[dict]:
    """예문. 표현 노트의 것이 노트의 순서로 먼저이고, 그 밖의 것(에이전트, 관리 화면)이 뒤다."""
    rows = session.scalars(
        select(Example).where(Example.word_id == word_id)
        .order_by(Example.note_order.is_(None), Example.note_order, Example.id)
    )
    return [
        {
            "sentence": example.sentence, "reading": example.reading, "korean": example.korean, "form": example.form,
            "written_by": example.written_by, "unsure": example.unsure,
        }
        for example in rows
    ]


def _similar(session: Session, word: Word) -> list[dict]:
    """표현 노트의 "비슷한 것". 단어장에 있는 것은 그 단어의 칸을 함께 준다."""
    if not word.similar:
        return []
    by_key: dict[str, list[Word]] = {}
    for other in session.scalars(select(Word).where(Word.id != word.id).order_by(Word.id)):
        by_key.setdefault(similar_key(other.surface), []).append(other)
    items = []
    for text in word.similar:
        found = by_key.get(similar_key(text), []) if similar_key(text) else []
        items.append({"text": text, "words": word_cards(session, found, merge=False) if found else []})
    return items


def _relations(session: Session, word_id: int) -> dict:
    other_id = case((WordRelation.word_a_id == word_id, WordRelation.word_b_id), else_=WordRelation.word_a_id)
    rows = session.execute(
        select(WordRelation, Word).join(Word, Word.id == other_id)
        .where(or_(WordRelation.word_a_id == word_id, WordRelation.word_b_id == word_id))
        .order_by(WordRelation.id)
    ).all()
    cards = word_cards(session, [other for _, other in rows], merge=False)
    groups = {kind: [] for kind in values.WORD_RELATION_KIND}
    for (relation, _), card in zip(rows, cards, strict=True):
        groups[relation.kind].append({"word": card, "note": relation.note})
    return groups


@router.get("/words/{id}")
def word_detail(id: str, session: DatabaseSession):
    word = _find_word(session, id)
    if isinstance(word, JSONResponse):
        return word

    other_readings = session.scalars(
        select(Word).where(Word.surface == word.surface, Word.reading != word.reading).order_by(Word.id)
    ).all()
    same_reading = session.scalars(
        select(Word).where(Word.reading == word.reading, Word.surface != word.surface)
        .order_by(Word.surface, Word.id)
    ).all()
    glosses = word_glosses(session, [word.id, *(other.id for other in other_readings)])
    links = word_kanji_links(session, [word.id]).get(word.id, ())

    return {
        "id": word.id,
        "surface": word.surface,
        "reading": word.reading,
        "pos": word.pos,
        "source": word.source,
        "glosses": [
            {"gloss": gloss.gloss, "written_by": gloss.written_by}
            for gloss in glosses.get(word.id, ())
        ],
        "needs_review": word.needs_review,
        "review_note": word.review_note,
        "fixes": open_fixes(session, word),
        "processing": _processing(session, word),
        "pattern": word.pattern,
        "examples": _examples(session, word.id),
        "similar": _similar(session, word),
        "kanji": [
            {
                "char": link.kanji.char, "meaning": link.kanji.meaning or None,
                "status": link.kanji.status, "reading_type": link.reading_type,
            }
            for link in links
        ],
        "other_readings": [
            {
                "id": other.id, "reading": other.reading,
                "glosses": [gloss.gloss for gloss in glosses.get(other.id, ())],
            }
            for other in other_readings
        ],
        "same_reading": word_cards(session, same_reading),
        "relations": _relations(session, word.id),
        # 단어장에 없는 비슷한 말·반대말(명세 "화면/v3 단어 상세")
        "outside": outside_rows(session, word.id),
    }


def _confirm(session: Session, item: Kanji | Word | JSONResponse) -> Response:
    if isinstance(item, JSONResponse):
        return item
    if item.needs_review:
        # 열린 후보를 모두 "맞음"으로 닫는다. 후보 하나씩 닫는 주소는 `api/fixes.py`에 있다.
        review.confirm_all(session, item)
        session.commit()
    return Response(status_code=204)


@router.post("/kanji/{char}/confirm", status_code=204)
def confirm_kanji(char: str, session: DatabaseSession) -> Response:
    return _confirm(session, _find_kanji(session, char))


@router.post("/words/{id}/confirm", status_code=204)
def confirm_word(id: str, session: DatabaseSession) -> Response:
    return _confirm(session, _find_word(session, id))

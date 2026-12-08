"""등록을 누른 자리에서 하는 일. `specs/workflow.md`의 "등록을 누른 자리에서 하는 일"과 `specs/api.md`의 "단어 등록"을 따른다.

형식을 검사하고, 사전에서 표기를 찾고, 이미 있는지 보고, 단어를 저장한 뒤 첫 단계를 시작한다.
"""
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from yomori.api.shapes import word_cards
from yomori.config import Settings
from yomori.importer.readings import hiragana, is_kana, is_kanji
from yomori.intake import steps
from yomori.intake.shapes import active_row
from yomori.jmdict.lookup import lookup_with_connection, open_dictionary
from yomori.jmdict.pos import pos_names
from yomori.models import Category, Intake, Word


class Invalid(ValueError):
    """받은 값의 형식이 맞지 않는다. 400으로 답한다."""


class Unavailable(RuntimeError):
    """지금 할 수 없다. 409로 답한다."""


@dataclass(frozen=True)
class Request:
    surface: str
    readings: list[str] | None
    categories: list[int]
    force: bool


def is_japanese(text: str) -> bool:
    """한자, 히라가나, 가타카나, 장음 기호와 々만으로 되어 있는가."""
    return bool(text) and all(is_kana(char) or is_kanji(char) or char == "々" for char in text)


def read_categories(session: Session, body: dict[str, Any]) -> list[int]:
    """창에서 고른 카테고리의 id. 단어와 표현이 같이 쓴다."""
    categories = body.get("categories", [])
    if categories is None:
        categories = []
    if not isinstance(categories, list) or not all(type(item) is int and 0 < item < 2 ** 63 for item in categories):
        raise Invalid("categories는 카테고리 id의 목록이다")
    categories = list(dict.fromkeys(categories))
    if categories:
        found = set(session.scalars(select(Category.id).where(Category.id.in_(categories))))
        missing = [item for item in categories if item not in found]
        if missing:
            raise Invalid("없는 카테고리다: " + ", ".join(map(str, missing)))
    return categories


def read_request(session: Session, body: Any) -> Request:
    if not isinstance(body, dict):
        raise Invalid("받는 것은 객체다")
    surface = body.get("surface")
    if not isinstance(surface, str) or not surface.strip():
        raise Invalid("surface가 비어 있다")
    surface = surface.strip()
    if not is_japanese(surface):
        raise Invalid("일본어 표기로 적는다")

    readings = body.get("readings")
    if readings is not None:
        if not isinstance(readings, list) or not readings or not all(
            isinstance(reading, str) and reading for reading in readings
        ):
            raise Invalid("readings는 고른 읽기의 목록이다")
        readings = list(dict.fromkeys(readings))

    categories = read_categories(session, body)

    force = body.get("force", False)
    if not isinstance(force, bool):
        raise Invalid("force는 참거짓이다")
    return Request(surface, readings, categories, force)


def register(
    session: Session, settings: Settings, body: Any, now: datetime, *, paused: bool, source: str = "화면 입력",
) -> dict[str, Any]:
    """`source`는 단어의 출처다. 추천을 등록할 때(`yomori/recommend/register.py`)만 "추천"이다."""
    request = read_request(session, body)
    surface = request.surface
    try:
        with open_dictionary(settings.dictionary_path) as connection:
            candidates = lookup_with_connection(surface, connection)
    except FileNotFoundError as exc:
        raise Unavailable(f"사전 파일이 없다: {settings.dictionary_path}") from exc
    existing = steps.find_words(session, surface)

    if not candidates:
        # 사전에는 없어도 노트에서 온 단어일 수 있다. 읽기를 모르므로 표기만 보고 있다고 알린다.
        if existing:
            return {"result": "exists", "word": word_cards(session, list(existing.values()))[0]}
        if not request.force:
            return {"result": "not_in_dict"}
        # 같은 말을 웹에서 확인하는 중이면 줄을 또 만들지 않는다.
        intake = session.scalar(select(Intake).where(
            Intake.surface == surface, Intake.in_dict.is_(False), Intake.word_id.is_(None),
            Intake.status.in_(steps.ACTIVE),
        ).order_by(Intake.id).limit(1))
        if intake is None:
            intake = Intake(
                surface=surface, categories=request.categories, in_dict=False, status="진행 중", created_at=now,
            )
            session.add(intake)
            steps.begin(session, intake, now)
            session.commit()
        return {"result": "queued", "items": [active_row(intake, paused)]}

    if request.readings is None:
        if len(candidates) > 1:
            return {"result": "choose_reading", "candidates": [
                {"reading": candidate.reading, "common": candidate.common} for candidate in candidates
            ]}
        chosen = candidates
    else:
        by_reading = {candidate.reading: candidate for candidate in candidates}
        unknown = [reading for reading in request.readings if reading not in by_reading]
        if unknown:
            raise Invalid("사전에 없는 읽기다: " + ", ".join(unknown))
        chosen = [by_reading[reading] for reading in request.readings]

    skipped = [existing[key] for candidate in chosen if (key := hiragana(candidate.reading)) in existing]
    fresh = [candidate for candidate in chosen if hiragana(candidate.reading) not in existing]
    if not fresh:
        return {"result": "exists", "word": word_cards(session, skipped)[0]}

    intakes = []
    for candidate in fresh:
        word = Word(
            surface=surface, reading=candidate.reading, source=source,
            pos=", ".join(pos_names(candidate.pos)) or None, agent_done=False,
        )
        session.add(word)
        steps.attach_categories(session, word, request.categories)
        intake = Intake(
            surface=surface, reading=candidate.reading, categories=request.categories, in_dict=True,
            status="진행 중", word=word, created_at=now,
        )
        session.add(intake)
        session.flush()
        steps.begin(session, intake, now)
        intakes.append(intake)
    session.commit()
    answer: dict[str, Any] = {"result": "queued", "items": [active_row(intake, paused) for intake in intakes]}
    if skipped:
        # 고른 읽기 가운데 이미 있던 것. 올리지 않았다.
        answer["skipped"] = word_cards(session, skipped)
    return answer

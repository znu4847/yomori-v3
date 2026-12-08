"""화면에서 표현을 넣는다. `specs/workflow.md`의 "화면에서 표현을 넣는 과정"과 `specs/api.md`의 "표현 등록"을 따른다.

칸은 표현 노트의 블록과 같다(표제, 읽기, 뜻, 붙는 꼴, 예문, 비슷한 것). 표현은 단어로 저장하고 출처는 "표현 입력"이다.
뜻은 내가 쓰므로 뜻 쓰기는 지나가고, 나머지 단계(한자 연결부터)는 화면에서 넣은 단어와 같다. 노트에는 적지 않는다.
"""
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from yomori.api.shapes import word_cards
from yomori.config import Settings
from yomori.importer.expressions import SCREEN_EXPRESSION_SOURCE, example_form, link_similar, lookup_surface, similar_key
from yomori.importer.parse import (
    gapped, has_hangul, is_expression_text, similar_items, split_glosses, unique_glosses, without_gaps,
)
from yomori.importer.readings import hiragana, is_kana, is_kanji, kana_only
from yomori.intake import steps
from yomori.intake.register import Invalid, Unavailable, read_categories
from yomori.intake.shapes import active_row
from yomori.jmdict.lookup import Candidate, lookup_with_connection, open_dictionary
from yomori.jmdict.pos import pos_names
from yomori.models import Example, Intake, Word, WordGloss

# 받는 글의 길이. 손으로 적는 칸이라 넉넉히 둔다.
MAX_TEXT = 500
MAX_EXAMPLES = 20
MAX_SIMILAR = 20


@dataclass(frozen=True)
class ExpressionRequest:
    surface: str
    reading: str | None
    glosses: list[str]
    pattern: str | None
    examples: list[tuple[str, str]]
    similar: list[str]
    categories: list[int]


def squeeze(text: str) -> str:
    """앞뒤와 안의 공백(전각 포함)을 한 칸으로 줄인다."""
    return " ".join(text.split())


def text_field(body: dict[str, Any], name: str, label: str) -> str:
    value = body.get(name)
    if value is None:
        return ""
    if not isinstance(value, str):
        raise Invalid(f"{name}는 글이다")
    if len(value) > MAX_TEXT:
        raise Invalid(f"{label}이 너무 길다")
    return value


def list_field(body: dict[str, Any], name: str, limit: int) -> list[Any]:
    value = body.get(name)
    if value is None:
        return []
    if not isinstance(value, list):
        raise Invalid(f"{name}는 목록이다")
    if len(value) > limit:
        raise Invalid(f"{name}는 {limit}개까지다")
    return value


def read_surface(value: str) -> str:
    """표제. 물결은 `〜`로 맞추고 공백은 뺀다(표현 노트의 제목과 같다)."""
    surface = "".join(gapped(value).split())
    if not surface:
        raise Invalid("표제를 적는다")
    if not is_expression_text(surface):
        raise Invalid("표제는 한자, 가나, 〜로 적는다")
    return surface


def read_reading(value: str) -> str | None:
    reading = without_gaps("".join(gapped(value).split()))
    if not reading:
        return None
    if not kana_only(reading):
        raise Invalid("읽기는 가나로 적는다")
    return reading


def read_examples(rows: list[Any]) -> list[tuple[str, str]]:
    """예문. 일본어와 한국어가 모두 빈 줄은 건너뛴다. 같은 문장은 한 번만 넣는다."""
    examples: dict[str, str] = {}
    for number, row in enumerate(rows, 1):
        if not isinstance(row, dict):
            raise Invalid("examples는 {sentence, korean}의 목록이다")
        sentence, korean = (row.get(key) if row.get(key) is not None else "" for key in ("sentence", "korean"))
        if not isinstance(sentence, str) or not isinstance(korean, str):
            raise Invalid("예문의 sentence와 korean은 글이다")
        if len(sentence) > MAX_TEXT or len(korean) > MAX_TEXT:
            raise Invalid(f"예문 {number}이 너무 길다")
        sentence, korean = squeeze(sentence), squeeze(korean)
        if not sentence and not korean:
            continue
        if not sentence or has_hangul(sentence) or not any(is_kana(char) or is_kanji(char) for char in sentence):
            raise Invalid(f"예문 {number}의 일본어 문장을 적는다")
        if korean and not has_hangul(korean):
            raise Invalid(f"예문 {number}의 한국어 뜻은 한국어로 적는다")
        # 칸이 나뉘어 있으니 노트의 줄처럼 `/`로 가르지 않는다. 한국어 뜻에 `/`가 있어도 된다.
        examples.setdefault(sentence, korean)
    return list(examples.items())


def read_expression_request(session: Session, body: Any) -> ExpressionRequest:
    if not isinstance(body, dict):
        raise Invalid("받는 것은 객체다")
    surface = read_surface(text_field(body, "surface", "표제"))
    reading = read_reading(text_field(body, "reading", "읽기"))

    raw_glosses = list_field(body, "glosses", MAX_EXAMPLES)
    if not all(isinstance(item, str) and len(item) <= MAX_TEXT for item in raw_glosses):
        raise Invalid("glosses는 뜻의 목록이다")
    # 뜻은 표현 노트처럼 쉼표로 나눈다. 괄호 안의 쉼표에서는 나누지 않는다.
    glosses = unique_glosses(squeeze(gloss) for gloss in split_glosses(", ".join(raw_glosses)) if squeeze(gloss))
    if not glosses:
        raise Invalid("뜻을 적는다")

    pattern = squeeze(text_field(body, "pattern", "붙는 꼴")) or None
    examples = read_examples(list_field(body, "examples", MAX_EXAMPLES))

    raw_similar = list_field(body, "similar", MAX_SIMILAR)
    if not all(isinstance(item, str) and len(item) <= MAX_TEXT for item in raw_similar):
        raise Invalid("similar는 표기의 목록이다")
    # 자기 자신은 뺀다. 견주는 꼴은 넣기가 비슷한 것을 이을 때와 같다.
    similar = [item for item in similar_items(", ".join(raw_similar)) if similar_key(item) != similar_key(surface)]
    return ExpressionRequest(
        surface, reading, glosses, pattern, examples, similar, read_categories(session, body),
    )


def same_word(session: Session, surface: str, reading: str) -> Word | None:
    """표제와 읽기가 같은 단어. 읽기는 가타카나를 히라가나로 바꿔서 견준다."""
    return steps.find_words(session, surface).get(hiragana(reading))


def register_expression(
    session: Session, settings: Settings, body: Any, now: datetime, *, paused: bool,
) -> dict[str, Any]:
    request = read_expression_request(session, body)
    surface = request.surface
    try:
        with open_dictionary(settings.dictionary_path) as connection:
            # 문형은 빈자리(`〜`)를 빼고 찾는다. 사전에 없는 것이 보통이고, 없어도 넣는다.
            candidates = lookup_with_connection(lookup_surface(surface), connection)
    except FileNotFoundError as exc:
        raise Unavailable(f"사전 파일이 없다: {settings.dictionary_path}") from exc

    reading = request.reading
    if reading is None and (existing := list(steps.find_words(session, surface).values())):
        # 읽기를 비웠는데 표제가 같은 단어가 있다. 단어 추가처럼 표기만 보고 있다고 알린다.
        return {"result": "exists", "word": word_cards(session, existing[:1])[0]}
    if reading is None:
        has_kanji = any(is_kanji(char) or char == "々" for char in surface)
        readings = list(dict.fromkeys(candidate.reading for candidate in candidates))
        if not has_kanji:
            reading = without_gaps(surface)
        elif len(readings) == 1:
            reading = readings[0]
        elif readings:
            return {"result": "choose_reading", "candidates": [
                {"reading": candidate.reading, "common": candidate.common}
                for candidate in {candidate.reading: candidate for candidate in candidates}.values()
            ]}
        else:
            return {"result": "need_reading"}

    existing = same_word(session, surface, reading)
    if existing is not None:
        return {"result": "exists", "word": word_cards(session, [existing])[0]}

    match: Candidate | None = next((c for c in candidates if hiragana(c.reading) == hiragana(reading)), None)
    word = Word(
        surface=surface, reading=reading, source=SCREEN_EXPRESSION_SOURCE,
        pos=(", ".join(pos_names(match.pos)) or None) if match is not None else None, agent_done=False,
        pattern=request.pattern, similar=request.similar or None,
    )
    session.add(word)
    session.add_all(
        WordGloss(word=word, position=position, gloss=gloss, written_by="옮겨 적음")
        for position, gloss in enumerate(request.glosses, 1)
    )
    # 예문은 내가 쓴 것이다. 적은 순서를 노트의 예문과 같은 자리(`note_order`)에 둔다.
    session.add_all(
        Example(
            word=word, sentence=sentence, reading="", korean=korean, form=example_form(surface, sentence),
            written_by="나", note_order=order,
        )
        for order, (sentence, korean) in enumerate(request.examples, 1)
    )
    steps.attach_categories(session, word, request.categories)
    intake = Intake(
        surface=surface, reading=reading, categories=request.categories, in_dict=match is not None,
        status="진행 중", word=word, created_at=now,
    )
    session.add(intake)
    try:
        session.flush()
    except IntegrityError:
        # 같은 표현을 거의 같은 때에 두 번 보냈다. 먼저 들어간 것을 알린다.
        session.rollback()
        existing_word = same_word(session, surface, reading)
        if existing_word is None:
            raise
        return {"result": "exists", "word": word_cards(session, [existing_word])[0]}
    # 비슷한 것이 단어장에 있으면 유의 관계(나)로 잇는다. 이 표현을 비슷한 것으로 적어 둔 다른 표현도 이때 이어진다.
    link_similar(session)
    steps.begin(session, intake, now)
    session.commit()
    return {"result": "queued", "items": [active_row(intake, paused)]}

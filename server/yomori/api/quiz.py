import random
from collections import defaultdict
from datetime import date
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from yomori.api.quiz_misses import retry_lines
from yomori.api.quiz_misses import router as misses_router
from yomori.api.quiz_readings import can_make, swaps, wrong_readings
from yomori.api import quiz_review
from yomori.api.quiz_review import DAILY_CAP, NEW_PER_DAY, due_ahead, due_words, today
from yomori.api.quiz_sentences import BlankQuiz, KanjiQuiz, Sentence, UnderlineQuiz
from yomori.api.quiz_pieces import ArrangeQuiz
from yomori.api.quiz_words import (
    OPPOSITE, SIMILAR, CategoryQuiz, ListeningQuiz, PatternQuiz, RelationQuiz, SurfaceQuiz, english_key, has_kanji,
)
from yomori.config import get_settings
from yomori.db import get_session
from yomori.importer.expressions import is_expression_source
from yomori.importer.readings import hiragana, is_kanji
from yomori.jmdict.lookup import open_dictionary
from yomori.jmdict.models import DictForm, DictSense
from yomori.kanjidic.lookup import has_kanji_dictionary, lookup_kanji
from yomori.kanjirel.lookup import has_relations, similar_map
from yomori.models import (
    Category, Example, Kanji, KanjiReading, MemoLink, ReviewNewWord, ReviewState, Word, WordCategory, WordGloss, WordKanji, WordRelation,
)
from yomori.values import QUIZ_TYPE

router = APIRouter(prefix="/api")
router.include_router(misses_router)
DatabaseSession = Annotated[Session, Depends(get_session)]

# 시험에서 씨앗을 준 것으로 바꿔 끼운다.
rng = random.Random()

DEFAULT_COUNT = 10
MAX_COUNT = 100
WRONG = 3
# 유형이 아닌 묶음. 틀린 문제만 다시 풀기와 오늘의 복습이다. 문제마다 유형이 따로 붙는다.
ROUNDS = ("retry", "review")


def _error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"code": code, "message": message})


def _is_id(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


@dataclass
class Entry:
    """단어 하나. 문제와 보기에는 처리가 끝났고 확인 필요가 아닌 것(`visible`)만 쓴다."""
    id: int
    surface: str
    reading: str
    visible: bool = True
    glosses: list[str] = field(default_factory=list)
    gloss_keys: set[str] = field(default_factory=set)
    categories: set[int] = field(default_factory=set)
    pos: str | None = None
    # 관계로 이어진 단어의 id와 그 종류. 처리 중이거나 확인 필요인 단어도 든다.
    related: dict[int, set[str]] = field(default_factory=dict)
    # 이 단어를 다루는 메모. 같은 훈을 다른 한자로 쓰는 단어들이 한 메모에 묶인다.
    memos: set[int] = field(default_factory=set)
    # 사전(JMdict)의 영어 뜻. 한국어 뜻은 한자어로 옮긴 것이 많아(빈궁, 궁핍) 뜻이 같은지 견주기에 모자라다.
    english: set[str] = field(default_factory=set)
    # 표현인가(표현 노트에 적었거나 화면에서 표현으로 넣은 것). 표현은 읽기 맞히기와 표기 맞히기에 내지 않는다(`〜`가 든 표기가 섞인다).
    expression: bool = False
    # 사전(JMdict)의 품사 꼬리표(v5r, vt 등). 빈칸에서 활용의 종류를 정하는 데 쓴다.
    tags: set[str] = field(default_factory=set)
    # 단어의 예문들. 단어마다 셋까지다(29).
    examples: list[Sentence] = field(default_factory=list)
    # 빈칸과 밑줄이 그 문제에 쓰려고 고른 예문 하나. 고를 때 단어를 베낀 것(`dataclasses.replace`)에만 있다.
    example: Sentence | None = None
    # 표현의 붙는 꼴(`동사 ない형 (する → せざる)`). 비었으면 None이다.
    pattern: str | None = None

    @property
    def meaning(self) -> str:
        return ", ".join(self.glosses)


def _words(session: Session) -> dict[int, Entry]:
    """단어장의 모든 단어. 처리 중이거나 확인 필요인 단어는 `visible`이 꺼져 있다."""
    entries = {
        id: Entry(
            id, surface, reading, done and not review, pos=pos, expression=is_expression_source(source),
            pattern=(pattern or "").strip() or None,
        )
        for id, surface, reading, done, review, pos, source, pattern in session.execute(
            select(Word.id, Word.surface, Word.reading, Word.agent_done, Word.needs_review, Word.pos, Word.source, Word.pattern)
            .order_by(Word.id)
        )
    }
    glosses = session.execute(
        select(WordGloss.word_id, WordGloss.gloss, WordGloss.gloss_key).order_by(WordGloss.position, WordGloss.id)
    )
    for word_id, gloss, gloss_key in glosses:
        if word_id in entries:
            entries[word_id].glosses.append(gloss)
            entries[word_id].gloss_keys.add(gloss_key)
    for word_id, category_id in session.execute(select(WordCategory.word_id, WordCategory.category_id)):
        if word_id in entries:
            entries[word_id].categories.add(category_id)
    for a, b, kind in session.execute(select(WordRelation.word_a_id, WordRelation.word_b_id, WordRelation.kind)):
        for one, other in ((a, b), (b, a)):
            if one in entries:
                entries[one].related.setdefault(other, set()).add(kind)
    for word_id, memo_id in session.execute(select(MemoLink.word_id, MemoLink.memo_id).where(MemoLink.word_id.is_not(None))):
        if word_id in entries:
            entries[word_id].memos.add(memo_id)
    for word_id, sentence, reading, korean, form, unsure in session.execute(
        select(Example.word_id, Example.sentence, Example.reading, Example.korean, Example.form, Example.unsure)
        .order_by(Example.id)
    ):
        if word_id in entries:
            entries[word_id].examples.append(Sentence(sentence, reading, korean, form, unsure))
    return entries


def _visible(words: dict[int, Entry]) -> dict[int, Entry]:
    return {id: entry for id, entry in words.items() if entry.visible}


def _dictionary_forms(surfaces: list[str]) -> dict[str, set[tuple[str, str]]]:
    """사전에 실린 표기마다의 (표제어, 읽기). 사전이 없으면 건너뛴다."""
    forms: dict[str, set[tuple[str, str]]] = defaultdict(set)
    path = get_settings().dictionary_path
    if not path.is_file():
        return forms
    with open_dictionary(path) as connection:
        for start in range(0, len(surfaces), 500):
            rows = connection.execute(
                select(DictForm.surface, DictForm.entry_id, DictForm.reading)
                .where(DictForm.surface.in_(surfaces[start:start + 500]))
            )
            for surface, entry_id, reading in rows:
                forms[surface].add((entry_id, hiragana(reading)))
    return forms


def _dictionary_meanings(entries: dict[int, Entry]) -> None:
    """단어마다 사전의 영어 뜻을 `english`에 채운다. 표기와 읽기가 같은 항목의, 그 표기에 걸린 뜻만 쓴다."""
    path = get_settings().dictionary_path
    if not path.is_file():
        return
    by_surface: dict[str, list[Entry]] = defaultdict(list)
    for entry in entries.values():
        by_surface[entry.surface].append(entry)
    surfaces = sorted(by_surface)
    with open_dictionary(path) as connection:
        forms: dict[str, list[tuple[str, str]]] = defaultdict(list)
        for start in range(0, len(surfaces), 500):
            for surface, entry_id, reading in connection.execute(
                select(DictForm.surface, DictForm.entry_id, DictForm.reading)
                .where(DictForm.surface.in_(surfaces[start:start + 500]))
            ):
                forms[surface].append((entry_id, hiragana(reading)))
        ids = sorted({entry_id for rows in forms.values() for entry_id, _ in rows})
        senses: dict[str, list[tuple[list[str], list[str], list[str]]]] = defaultdict(list)
        for start in range(0, len(ids), 500):
            for entry_id, glosses, kanji, pos in connection.execute(
                select(DictSense.entry_id, DictSense.glosses, DictSense.applies_to_kanji, DictSense.pos)
                .where(DictSense.entry_id.in_(ids[start:start + 500]))
            ):
                senses[entry_id].append((glosses, kanji, pos))
    for surface, rows in forms.items():
        for entry in by_surface[surface]:
            reading = hiragana(entry.reading)
            for entry_id in {entry_id for entry_id, form_reading in rows if form_reading == reading}:
                for glosses, kanji, pos in senses[entry_id]:
                    if "*" in kanji or surface in kanji:
                        entry.english.update(english_key(gloss) for gloss in glosses)
                        entry.tags.update(pos or [])
        for entry in by_surface[surface]:
            entry.english.discard("")


def _dictionary_readings(surfaces: list[str]) -> dict[str, set[str]]:
    """사전에 실린 읽기. 단어장에 없어도 맞는 읽기이므로 오답으로 쓰지 않는다."""
    readings: dict[str, set[str]] = defaultdict(set)
    for surface, forms in _dictionary_forms(surfaces).items():
        readings[surface] = {reading for _, reading in forms}
    return readings


def _kanji_readings(session: Session, chars: set[str]) -> tuple[dict[str, list], dict[str, list]]:
    """한자마다의 읽기. 앞은 읽기를 한자마다 가르는 데 쓰는 것(사전과 책의 카드), 뒤는 오답에 바꿔 넣는 것이다.

    바꿔 넣는 것은 단어장에 읽기가 있는 한자이면 그 읽기다(카드의 것, 또는 35에서 임시 한자에 채운 상용 음훈).
    읽기가 없는 임시 한자는 사전(KANJIDIC)의 음만 쓴다. 사전의 훈에는 かぶり(頭), ちきり(巾)처럼 드문 것이 많아서다.
    사전이 없으면 둘 다 비어 있다.
    """
    path = get_settings().dictionary_path
    if not path.is_file() or not chars:
        return {}, {}
    with open_dictionary(path) as connection:
        if not has_kanji_dictionary(connection):
            return {}, {}
        dictionary = {char: entry.readings for char, entry in lookup_kanji(chars, connection).items()}
    cards: dict[str, list] = defaultdict(list)
    for char, kind, reading, surface in session.execute(
        select(Kanji.char, KanjiReading.kind, KanjiReading.reading, KanjiReading.surface)
        .join(KanjiReading, KanjiReading.kanji_id == Kanji.id).where(Kanji.char.in_(chars))
    ):
        cards[char].append((kind, reading, surface))
    split = {char: [*dictionary.get(char, []), *cards.get(char, [])] for char in chars}
    choices = {
        char: cards[char] if cards.get(char) else [row for row in dictionary.get(char, []) if row[0] == "음"]
        for char in chars
    }
    return split, choices


class ReadingQuiz:
    """읽기 맞히기. 한자가 있는 단어의 읽기를 묻는다.

    탁음, 장음, 촉음으로 바꿀 곳이 둘 없는 단어(会話)는 한자 하나의 읽기를 그 한자의 다른 읽기로 바꾼 것(`swaps`)을 더한다.
    """

    def __init__(self, session: Session, entries: dict[int, Entry], candidates: list[Entry]):
        candidates = [
            entry for entry in candidates
            if not entry.expression and any(is_kanji(char) or char == "々" for char in entry.surface)
        ]
        ids = [entry.id for entry in candidates]
        # 그 표기의 다른 읽기는 오답으로 쓰지 않는다. 처리 중이거나 확인 필요인 단어의 읽기도 센다.
        self.taken = _dictionary_readings(sorted({entry.surface for entry in candidates}))
        for surface, reading in session.execute(select(Word.surface, Word.reading)):
            self.taken[surface].add(hiragana(reading))
        types: dict[int, set[str]] = defaultdict(set)
        for word_id, reading_type in session.execute(
            select(WordKanji.word_id, WordKanji.reading_type).where(WordKanji.word_id.in_(ids))
        ):
            types[word_id].add(reading_type)
        self.on_only = {word_id for word_id, kinds in types.items() if kinds == {"음독"}}
        self.extra: dict[int, list] = {}
        self.askable = [entry for entry in candidates if can_make(*self._arguments(entry))]
        rest = [entry for entry in candidates if entry not in self.askable]
        readings, choices = _kanji_readings(session, {char for entry in rest for char in entry.surface if is_kanji(char)})
        if readings:
            for entry in rest:
                self.extra[entry.id] = swaps(entry.surface, hiragana(entry.reading), readings, choices)
            ok = {entry.id for entry in rest if self.extra[entry.id] and can_make(*self._arguments(entry), self.extra[entry.id])}
            self.askable = [entry for entry in candidates if entry in self.askable or entry.id in ok]

    def _arguments(self, entry: Entry) -> tuple[str, str, bool, set[str]]:
        reading = hiragana(entry.reading)
        return entry.surface, reading, entry.id in self.on_only, self.taken[entry.surface] - {reading}

    def options(self, entry: Entry) -> tuple[str, list[str]]:
        surface, reading, on_only, taken = self._arguments(entry)
        return reading, wrong_readings(surface, reading, on_only, taken, rng, self.extra.get(entry.id, ())) or []


class MeaningQuiz:
    """뜻 맞히기. 보기는 단어의 뜻 전체다. 오답은 다른 단어의 뜻이다."""

    def __init__(self, entries: dict[int, Entry], candidates: list[Entry]):
        self.pool = [entry for entry in entries.values() if entry.glosses]
        self.askable = [
            entry for entry in candidates
            if entry.glosses and len(self._take(entry, self.pool)) == WRONG
        ]

    def _others(self, entry: Entry, pool: Iterable[Entry]) -> Iterator[str]:
        """오답으로 쓸 수 있는 뜻. 표기가 같은 단어의 뜻과 정답과 겹치는 뜻은 쓰지 않는다."""
        for other in pool:
            if other.surface != entry.surface and not other.gloss_keys & entry.gloss_keys:
                yield other.meaning

    def _take(self, entry: Entry, pool: Iterable[Entry], taken: list[str] | None = None) -> list[str]:
        taken = [] if taken is None else taken
        for meaning in self._others(entry, pool):
            if len(taken) == WRONG:
                break
            if meaning != entry.meaning and meaning not in taken:
                taken.append(meaning)
        return taken

    def options(self, entry: Entry) -> tuple[str, list[str]]:
        # 같은 카테고리의 단어에서 먼저 고르고, 모자라면 아무 단어에서 고른다.
        shuffled = rng.sample(self.pool, len(self.pool))
        same = [other for other in shuffled if other.categories & entry.categories]
        return entry.meaning, self._take(entry, shuffled, self._take(entry, same))


class Wordbook:
    """주소 하나를 부르는 동안 읽은 단어장. 사전에서 읽는 것은 처음 쓸 때 한 번만 읽는다."""

    def __init__(self, session: Session):
        self.session = session
        self.words = _words(session)
        self.entries = _visible(self.words)
        self._everyone: dict[str, list[Entry]] | None = None
        self._forms: dict[str, set[tuple[str, str]]] | None = None

    @property
    def everyone(self) -> dict[str, list[Entry]]:
        """표기마다 그렇게 적는 모든 단어. 사전의 영어 뜻을 채워 둔다."""
        if self._everyone is None:
            _dictionary_meanings(self.words)
            self._everyone = defaultdict(list)
            for word in self.words.values():
                self._everyone[word.surface].append(word)
        return self._everyone

    @property
    def forms(self) -> dict[str, set[tuple[str, str]]]:
        if self._forms is None:
            self._forms = _dictionary_forms(sorted({word.surface for word in self.words.values() if has_kanji(word.surface)}))
        return self._forms

    def similar_kanji(self, chars: set[str]) -> dict[str, list[str]]:
        """형태가 비슷한 한자. 사전에 한자 관계가 없으면 비어 있다."""
        path = get_settings().dictionary_path
        if not path.is_file() or not chars:
            return {}
        with open_dictionary(path) as connection:
            return similar_map(chars, connection) if has_relations(connection) else {}

    @property
    def known_kanji(self) -> set[str]:
        """단어장에 있는 한자(임시 한자도)."""
        return set(self.session.scalars(select(Kanji.char)))


def _maker(kind: str, book: Wordbook, candidates: list[Entry]):
    session, entries = book.session, book.entries
    if kind == "reading":
        return ReadingQuiz(session, entries, candidates)
    if kind == "meaning":
        return MeaningQuiz(entries, candidates)
    if kind in ("surface", "listening"):
        # 표현은 문제로도 오답으로도 쓰지 않는다.
        plain = {id: entry for id, entry in entries.items() if not entry.expression}
        make = SurfaceQuiz if kind == "surface" else ListeningQuiz
        return make(plain, [entry for entry in candidates if not entry.expression], book.forms, book.everyone)
    if kind == "pattern":
        return PatternQuiz(entries, candidates)
    if kind == "arrange":
        # 표현도 낸다. 표현의 예문은 내가 노트에 쓴 문장이다.
        return ArrangeQuiz(candidates)
    if kind == "category":
        names = dict(session.execute(select(Category.id, Category.name)).all())
        return CategoryQuiz(entries, candidates, names, book.everyone)
    # 표현(〜ざるを得ない)은 한자, 빈칸, 밑줄에도 내지 않는다. 표기에 물결(〜)이 들고 예문에 그 꼴 그대로 나오지 않아서다.
    words = [entry for entry in candidates if not entry.expression]
    plain_all = {id: entry for id, entry in entries.items() if not entry.expression}
    if kind == "kanji":
        chars = {char for entry in words for char in entry.surface if is_kanji(char)}
        return KanjiQuiz(words, book.everyone, book.similar_kanji(chars), book.known_kanji, _dictionary_forms)
    if kind == "blank":
        return BlankQuiz(plain_all, words, book.everyone, rng)
    if kind == "underline":
        return UnderlineQuiz(plain_all, words, book.everyone, rng)
    return RelationQuiz(entries, candidates, SIMILAR if kind == "synonym" else OPPOSITE, book.everyone)


def _options(maker, entry: Entry) -> dict:
    if isinstance(maker, (ReadingQuiz, MeaningQuiz)):
        answer, wrong = maker.options(entry)
        return {"answer": answer, "wrong": wrong}
    return maker.options(entry, rng)


def _question(maker, entry: Entry) -> dict:
    made = _options(maker, entry)
    answer = made.pop("answer")
    options = [answer, *made.pop("wrong")]
    rng.shuffle(options)
    return {
        "word_id": entry.id, "surface": entry.surface, "reading": entry.reading, "glosses": entry.glosses,
        "options": options, "answer": options.index(answer), **made,
    }


def _retry(book: Wordbook, excluded: set[int], count: int) -> dict:
    """틀린 문제만 다시 풀기. 이력에 남은 단어를 마지막에 틀린 유형으로 낸다. 범위는 걸지 않는다."""
    by_type: dict[str, list[Entry]] = defaultdict(list)
    for word_id, kind in retry_lines(book.session):
        if word_id in book.entries and word_id not in excluded:
            by_type[kind].append(book.entries[word_id])
    makers = {kind: _maker(kind, book, candidates) for kind, candidates in by_type.items()}
    askable = [(kind, entry) for kind, maker in makers.items() for entry in maker.askable]
    picked = rng.sample(askable, min(count, len(askable)))
    return {
        "questions": [{**_question(makers[kind], entry), "type": kind} for kind, entry in picked],
        "remaining": len(askable) - len(picked),
    }


# 오늘의 복습에서 낼 수 있는지 볼 때 먼저 보는 유형. 뜻 맞히기는 싸고 거의 모든 단어를 낼 수 있다.
CHEAP_FIRST = ("meaning",)


def _review_due(book: Wordbook, excluded: set[int], on: date | None) -> list[Entry]:
    """기한이 된 단어. 기한이 오래 지난 것이 앞이고, 기한이 같은 것끼리는 받을 때마다 섞는다.

    처리 중이거나 확인 필요인 단어는 빠진다. 그 단어의 복습 상태는 그대로다.
    """
    due: dict[date, list[Entry]] = defaultdict(list)
    for word_id, when in due_words(book.session, on):
        if word_id in book.entries and word_id not in excluded:
            due[when].append(book.entries[word_id])
    return [entry for when in sorted(due) for entry in rng.sample(due[when], len(due[when]))]


def _askable_ids(book: Wordbook, words: list[Entry], without: frozenset[str] = frozenset()) -> set[int]:
    """어느 유형으로든 지금 낼 수 있는 단어.

    유형마다 만드는 쪽을 모든 단어로 세우면 느리다. 싼 유형부터 보고, 이미 낼 수 있는 것으로 나온 단어는 다음 유형에 넘기지 않는다.
    """
    left, askable = words, set()
    for kind in (*CHEAP_FIRST, *(kind for kind in QUIZ_TYPE if kind not in CHEAP_FIRST)):
        if kind in without:
            continue
        if not left:
            break
        found = {entry.id for entry in _maker(kind, book, left).askable}
        askable |= found
        left = [entry for entry in left if entry.id not in found]
    return askable


def _new_candidates(book: Wordbook) -> list[Entry]:
    """새 단어로 들일 수 있는 단어. 아직 퀴즈에 나온 적이 없고, 처리가 끝났고 확인 필요가 아니며, 표현이 아닌 것.

    등록 한자가 하나라도 든 단어가 먼저이고, 그 안에서는 id 차례다.
    """
    session = book.session
    seen = set(session.scalars(select(ReviewState.word_id)))
    registered = set(session.scalars(
        select(WordKanji.word_id).join(Kanji, Kanji.id == WordKanji.kanji_id).where(Kanji.status == "등록")
    ))
    words = [entry for entry in book.entries.values() if entry.id not in seen and not entry.expression]
    return sorted(words, key=lambda entry: (entry.id not in registered, entry.id))


def new_words(book: Wordbook, on: date) -> list[Entry]:
    """오늘 들인 새 단어 가운데 아직 풀지 않은 것. 들인 차례다. 둘이 한꺼번에 처음 들이면 늦은 쪽이 다시 읽는다."""
    try:
        return _new_words(book, on)
    except IntegrityError:
        book.session.rollback()
        return _new_words(book, on)


def _new_words(book: Wordbook, on: date) -> list[Entry]:
    """그날 처음 부를 때 설정의 수만큼 골라 남긴다(`review_new_word`). 같은 날 다시 불러도 더 들이지 않는다.
    설정의 수를 늘리면 모자란 만큼 더 들이고, 줄이면 풀지 않은 것을 뒤에서부터 뺀다. 푼 단어는 복습 상태가 생겨 빠진다.
    """
    session = book.session
    wanted = quiz_review.setting(session).new_per_day
    rows, changed = quiz_review.new_word_rows(session, on)
    answered = quiz_review.has_state(session, [row.word_id for row in rows])
    if len(rows) < wanted:
        taken = {row.word_id for row in rows}
        candidates = [entry for entry in _new_candidates(book) if entry.id not in taken]
        need = wanted - len(rows)
        # 거의 모든 단어를 낼 수 있다. 모자랄 때만 다음 토막을 본다.
        step = max(need * 3, 30)
        for start in range(0, len(candidates), step):
            chunk = candidates[start:start + step]
            askable = _askable_ids(book, chunk)
            for entry in chunk:
                if need and entry.id in askable:
                    row = ReviewNewWord(word_id=entry.id, day=on)
                    session.add(row)
                    rows.append(row)
                    need -= 1
                    changed = True
            if not need:
                break
    elif len(rows) > wanted:
        for row in reversed(list(rows)):
            if len(rows) <= wanted:
                break
            if row.word_id not in answered:
                session.delete(row)
                rows.remove(row)
                changed = True
    # 바뀐 것이 있을 때만 쓴다(설정의 줄을 새로 만든 때도). 같은 날 다시 읽는 것은 쓰지 않는다.
    if changed or session.new:
        session.commit()
    return [book.entries[row.word_id] for row in rows if row.word_id not in answered and row.word_id in book.entries]


@dataclass
class ReviewPlan:
    """오늘의 복습에 지금 낼 것. 복습(기한이 된 단어, 하루 상한 안)이 먼저이고 새 단어가 뒤다."""
    reviews: list[Entry]
    new: list[Entry]
    # 하루 상한을 넘어 다음 날로 가는, 기한이 된 단어의 수
    held: int

    @property
    def lines(self) -> list[Entry]:
        return [*self.reviews, *self.new]


def review_plan(
    book: Wordbook, excluded: set[int], on: date | None = None, without: frozenset[str] = frozenset(),
) -> ReviewPlan:
    """오늘의 복습. 기한이 된 단어(차례는 `_review_due`)를 오늘 남은 상한만큼, 그 뒤에 오늘 들인 새 단어를 둔다.

    어느 유형으로도 지금 낼 수 없는 단어는 빠진다. 상한은 오늘 기한이 된 채로 이미 푼 단어(`reviewed_on`)를 뺀 나머지다.
    """
    on = on or today()
    words = _review_due(book, excluded, on)
    askable = _askable_ids(book, words, without)
    due = [entry for entry in words if entry.id in askable]
    room = max(0, quiz_review.setting(book.session).daily_cap - quiz_review.reviewed_today(book.session, on))
    fresh = [entry for entry in new_words(book, on) if entry.id not in excluded]
    fresh_askable = _askable_ids(book, fresh, without)
    return ReviewPlan(due[:room], [entry for entry in fresh if entry.id in fresh_askable], max(0, len(due) - room))


def review_lines(
    book: Wordbook, excluded: set[int], on: date | None = None, without: frozenset[str] = frozenset(),
) -> list[Entry]:
    """오늘의 복습에 낼 수 있는 단어. 차례는 `review_plan`과 같다."""
    return review_plan(book, excluded, on, without).lines


def _review(book: Wordbook, excluded: set[int], count: int, without: frozenset[str] = frozenset()) -> dict:
    """오늘의 복습. 기한이 된 단어를 기한이 오래 지난 것부터, 그 뒤에 오늘의 새 단어를 낸다. 범위는 걸지 않는다.

    유형은 단어마다 그 단어로 낼 수 있는 유형 가운데서 고른다. 모든 유형의 만드는 쪽은 이번에 낼 단어로만 세운다.
    """
    # without은 화면이 낼 수 없는 유형이다. 일본어 목소리가 없는 브라우저는 듣기를 뺀다.
    kinds = tuple(kind for kind in QUIZ_TYPE if kind not in without)
    lines = review_lines(book, excluded, without=without)
    picked = lines[:count]
    makers = {kind: _maker(kind, book, picked) for kind in kinds} if picked else {}
    # 낼 수 있는 단어는 만드는 쪽이 가진 것으로 낸다. 빈칸과 밑줄은 예문을 하나 고른 단어의 사본(29)을 가진다.
    askable = {kind: {entry.id: entry for entry in maker.askable} for kind, maker in makers.items()}
    questions = []
    for entry in picked:
        usable = [kind for kind in kinds if entry.id in askable[kind]]
        if usable:
            kind = rng.choice(usable)
            questions.append({**_question(makers[kind], askable[kind][entry.id]), "type": kind})
    return {"questions": questions, "remaining": len(lines) - len(picked)}


def _setting_body(session: Session) -> dict:
    found = quiz_review.setting(session)
    return {"new_per_day": found.new_per_day, "daily_cap": found.daily_cap}


@router.get("/quiz/review")
def quiz_review_count(session: DatabaseSession):
    """오늘의 복습. 오늘(서버의 시각), 지금 낼 수 있는 수와 그 나눔, 앞으로 7일의 기한, 설정이다."""
    on = today()
    book = Wordbook(session)
    plan = review_plan(book, set(), on)
    return {
        "today": on.isoformat(), "due": len(plan.lines), "reviews": len(plan.reviews), "new": len(plan.new),
        "held": plan.held,
        "ahead": [
            {"day": day.isoformat(), "due": sum(1 for word_id in ids if word_id in book.entries)}
            for day, ids in due_ahead(session, on)
        ],
        **_setting_body(session),
    }


@router.put("/quiz/review/setting")
def quiz_review_setting(session: DatabaseSession, body: Annotated[Any, Body()] = None):
    """오늘의 복습의 설정을 바꾼다. 보낸 것만 바꾼다."""
    if not isinstance(body, dict) or not body or set(body) - {"new_per_day", "daily_cap"}:
        return _error(400, "invalid", "받는 것은 new_per_day, daily_cap 가운데 하나 이상을 가진 객체다")
    for name, (low, high) in (("new_per_day", NEW_PER_DAY), ("daily_cap", DAILY_CAP)):
        if name in body and not (_is_id(body[name]) and low <= body[name] <= high):
            return _error(400, "invalid", f"{name}은 {low}에서 {high}까지의 숫자다")
    found = quiz_review.setting(session)
    for name in ("new_per_day", "daily_cap"):
        if name in body:
            setattr(found, name, body[name])
    session.commit()
    return _setting_body(session)


@router.get("/quiz/types")
def quiz_types(session: DatabaseSession):
    """유형마다 단어장 전체에서 낼 수 있는 단어의 수."""
    book = Wordbook(session)
    candidates = list(book.entries.values())
    return {"askable": {kind: len(_maker(kind, book, candidates).askable) for kind in QUIZ_TYPE}}


@router.post("/quiz")
def quiz(session: DatabaseSession, body: Annotated[Any, Body()] = None):
    if not isinstance(body, dict):
        return _error(400, "invalid", "받는 것은 객체다")
    kind = body.get("type")
    if kind not in (*QUIZ_TYPE, *ROUNDS):
        return _error(400, "invalid", "type은 " + ", ".join((*QUIZ_TYPE, *ROUNDS)) + " 가운데 하나다")
    category_id = body.get("category_id")
    if category_id is not None and not _is_id(category_id):
        return _error(400, "invalid", "category_id는 숫자이거나 비어 있어야 한다")
    exclude = body.get("exclude")
    if exclude is None:
        exclude = []
    if not isinstance(exclude, list) or not all(_is_id(id) for id in exclude):
        return _error(400, "invalid", "exclude는 단어 id의 목록이다")
    count = body.get("count", DEFAULT_COUNT)
    if not _is_id(count) or not 1 <= count <= MAX_COUNT:
        return _error(400, "invalid", f"count는 1에서 {MAX_COUNT}까지의 숫자다")
    without = body.get("without")
    if without is None:
        without = []
    if not isinstance(without, list) or not all(type_ in QUIZ_TYPE for type_ in without):
        return _error(400, "invalid", "without은 유형의 목록이다")

    book = Wordbook(session)
    entries = book.entries
    excluded = set(exclude)
    if kind == "retry":
        return _retry(book, excluded, count)
    if kind == "review":
        return _review(book, excluded, count, frozenset(without))
    if category_id is None:
        scope = set(entries)
    else:
        # 범위를 넘는 숫자는 글자로 견준다. SQLite가 정수 열과 비교한다.
        if session.scalar(select(Category.id).where(Category.id == str(category_id))) is None:
            return _error(404, "not_found", "그런 카테고리가 없다")
        scope = {id for id, entry in entries.items() if category_id in entry.categories}
    candidates = [entries[id] for id in sorted(scope - excluded)]

    maker = _maker(kind, book, candidates)
    picked = rng.sample(maker.askable, min(count, len(maker.askable)))
    return {"questions": [_question(maker, entry) for entry in picked], "remaining": len(maker.askable) - len(picked)}

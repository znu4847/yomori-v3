"""표기 맞히기, 같은 카테고리, 동의어, 반의어의 문제와 오답.

보기는 모두 단어장에 있는 단어의 표기다. 처리가 끝났고 확인 필요가 아닌 단어만 쓴다.
"""
from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Callable, Iterable
from random import Random
from typing import TYPE_CHECKING

from yomori.api.quiz_readings import FROM_HALF, TO_CLEAR, VOWEL, _is_long_mark
from yomori.importer.readings import hiragana, is_kanji

if TYPE_CHECKING:
    from yomori.api.quiz import Entry

WRONG = 3
SIMILAR = ("동의", "유의")
OPPOSITE = ("반의",)


def has_kanji(surface: str) -> bool:
    return any(is_kanji(char) or char == "々" for char in surface)


def kanji_of(surface: str) -> frozenset[str]:
    return frozenset(char for char in surface if is_kanji(char))


def pos_class(pos: str | None) -> str | None:
    """품사를 크게 가른 것. 오답을 같은 품사에서 고르려고 쓴다."""
    parts = [part.strip() for part in (pos or "").split(",") if part.strip()]
    for name in ("동사", "い형용사"):
        if name in parts:
            return name
    if "する동사" in parts:
        return "する명사"
    for name in ("な형용사", "명사"):
        if name in parts:
            return name
    return parts[0] if parts else None


def skeleton(reading: str) -> str:
    """탁음, 장음, 촉음을 지운 읽기. こうじょう, こうしょう, こしょう가 모두 こしょ가 된다."""
    return "".join(
        FROM_HALF.get(char, TO_CLEAR.get(char, char))
        for index, char in enumerate(reading)
        if char != "っ" and not _is_long_mark(reading, index)
    )


def sound(reading: str) -> str:
    """귀로 들리는 소리. 늘이는 글자(こう의 う, こお의 お, せい의 い, ねえ의 え, にい의 い)를 ー로, ぢ와 づ를 じ와 ず로 맞춘다.
    氷(こおり)와 小売(こうり), 頬(ほお)와 法(ほう)는 같은 소리다."""
    heard = []
    for index, char in enumerate(reading):
        before = VOWEL.get(reading[index - 1]) if index else None
        if _is_long_mark(reading, index) or (char, before) in (("え", "e"), ("い", "i"), ("あ", "a")):
            heard.append("ー")
        else:
            heard.append({"ぢ": "じ", "づ": "ず"}.get(char, char))
    return "".join(heard)


def near(reading: str) -> set[str]:
    """한 글자를 뺀 꼴들. 한 글자만 다른 두 읽기는 이 가운데 하나를 함께 가진다."""
    return {reading} | {reading[:index] + reading[index + 1:] for index in range(len(reading))}


def one_apart(one: str, other: str) -> bool:
    """한 글자만 다른가. 한 글자를 바꾸거나 넣거나 뺀 것이다."""
    if len(one) == len(other):
        return sum(a != b for a, b in zip(one, other)) == 1
    short, long = sorted((one, other), key=len)
    return len(long) - len(short) == 1 and any(long[:index] + long[index + 1:] == short for index in range(len(long)))


def shared_end(one: str, other: str) -> int:
    """앞이나 뒤에서 이어서 같은 글자의 수 가운데 큰 쪽."""
    limit = min(len(one), len(other))
    front = next((index for index in range(limit) if one[index] != other[index]), limit)
    back = next((index for index in range(limit) if one[-1 - index] != other[-1 - index]), limit)
    return max(front, back)


def frame(surface: str) -> re.Pattern[str]:
    """표기에 적힌 가나의 틀. 堅い는 `.+い`다. 읽기가 이 틀에 맞지 않는 표기는 읽기만 보고 버릴 수 있다."""
    pattern, wild = "", False
    for char in surface:
        if is_kanji(char) or char == "々":
            if not wild:
                pattern += ".+"
            wild = True
        else:
            pattern += re.escape(hiragana(char))
            wild = False
    return re.compile(pattern)


def english_key(gloss: str) -> str:
    """사전의 영어 뜻 하나를 견줄 꼴로. 괄호를 지우고 소문자로, 동사의 to를 뗀다."""
    gloss = re.sub(r"\([^()]*\)", "", gloss).strip().lower()
    return re.sub(r"^to ", "", gloss).strip()


def english_heads(english: set[str]) -> set[str]:
    """영어 뜻과 그 뒤 낱말. great poverty는 poverty로도 견준다. 짧은 낱말은 뜻이 넓어 쓰지 않는다."""
    heads = set(english)
    for gloss in english:
        words = gloss.split()
        if len(words) > 1 and len(words[-1]) >= 5:
            heads.add(words[-1])
    return heads


def alike_in_english(one: Entry, other: Entry) -> bool:
    """사전의 영어 뜻이 하나라도 겹치는가. 貧乏(poor, poverty-stricken)와 窮乏(poverty, penury)는 겹치지 않지만
    貧困(poverty)와 窮乏는 겹친다."""
    return bool(one.english and other.english) and bool(
        one.english & english_heads(other.english) or english_heads(one.english) & other.english
    )


def same_meaning(one: Entry, other: Entry) -> bool:
    """뜻이 같다고 볼 수 있는가. 뜻이 하나라도 겹치거나, 관계로 이어졌거나, 같은 메모가 함께 다루거나,
    사전의 영어 뜻이 겹친다."""
    return (
        bool(one.gloss_keys & other.gloss_keys) or other.id in one.related or bool(one.memos & other.memos)
        or alike_in_english(one, other)
    )


def take(tiers: Iterable[Iterable[Entry]], allowed: Callable[[Entry], bool], taken_surfaces: set[str]) -> list[Entry]:
    """앞의 묶음부터 차례로 오답 셋을 고른다. 표기가 겹치지 않게 한다."""
    picked: list[Entry] = []
    surfaces = set(taken_surfaces)
    for tier in tiers:
        for entry in tier:
            if len(picked) == WRONG:
                return picked
            if entry.surface not in surfaces and allowed(entry):
                picked.append(entry)
                surfaces.add(entry.surface)
    return picked


def shuffled(entries: Iterable[Entry], rng: Random | None) -> Iterable[Entry]:
    """rng가 없으면(낼 수 있는지만 따질 때) 섞지 않고 그대로 둔다."""
    if rng is None:
        return entries
    entries = list(entries)
    rng.shuffle(entries)
    return entries


def every_spelling(everyone: dict[str, list[Entry]], allowed: Callable[[Entry], bool]) -> Callable[[Entry], bool]:
    """보기에는 표기만 보인다. 그 표기로 적는 단어가 모두(처리 중이거나 확인 필요인 단어도) 오답이어야 쓴다.
    生(なま)는 오답이어도 生(せい)가 정답일 수 있다."""
    return lambda other: all(allowed(word) for word in everyone[other.surface])


def index(entries: Iterable[Entry], keys: Callable[[Entry], Iterable]) -> dict:
    found: dict = defaultdict(list)
    for entry in entries:
        for key in keys(entry):
            found[key].append(entry)
    return found


def gather(groups: dict, keys: Iterable) -> list[Entry]:
    """여러 묶음을 겹치지 않게 모은다. 순서는 묶음의 차례다."""
    return list({entry.id: entry for key in keys for entry in groups.get(key, ())}.values())


class SurfaceQuiz:
    """표기 맞히기. 읽기와 뜻을 보여 주고 표기를 묻는다. 오답은 읽기가 같거나 비슷한 다른 단어의 표기다.

    비슷한 읽기는 가까운 것부터 넷이다. 읽기가 같은 것, 탁음과 장음과 촉음만 다른 것, 한 글자만 다른 것,
    한자를 함께 쓰고 글자 수가 같고 읽기의 앞이나 뒤 두 글자가 같은 것(死去와 消去).
    """

    def __init__(
        self, entries: dict[int, Entry], candidates: list[Entry], forms: dict[str, set[tuple[str, str]]],
        everyone: dict[str, list[Entry]], homophones: bool = True,
    ):
        # forms는 사전에 실린 표기마다의 (표제어, 읽기)다. everyone은 표기마다 그렇게 적는 모든 단어다.
        # homophones가 꺼져 있으면(듣기) 정답의 읽기로 읽을 수 있는 표기를 하나도 쓰지 않는다. 소리로는 가릴 수 없다.
        self.forms = forms
        self.homophones = homophones
        pool = [entry for entry in entries.values() if entry.glosses and has_kanji(entry.surface)]
        self.readings = {entry.id: hiragana(entry.reading) for entry in pool}
        self.frames = {entry.id: frame(entry.surface) for entry in pool}
        self.same = index(pool, lambda entry: [self.readings[entry.id]])
        self.alike = index(pool, lambda entry: [skeleton(self.readings[entry.id])])
        self.close = index(pool, lambda entry: near(self.readings[entry.id]))
        self.written = index(pool, lambda entry: kanji_of(entry.surface))
        # 처리 중이거나 확인 필요인 단어의 읽기도 센다. 그 표기를 그렇게도 읽는다는 뜻이다.
        self.spelled = {surface: {hiragana(word.reading) for word in words} for surface, words in everyone.items()}
        self.askable = [entry for entry in candidates if entry.id in self.readings and len(self._wrong(entry, None)) == WRONG]

    def _wrong(self, entry: Entry, rng: Random | None) -> list[Entry]:
        reading = self.readings[entry.id]
        # 같은 표제어의 다른 표기(堅い와 硬い)는 같은 단어다.
        mine = {head for head, form_reading in self.forms.get(entry.surface, ()) if form_reading == reading}

        def allowed(other: Entry) -> bool:
            if not self.frames[other.id].fullmatch(reading) or same_meaning(entry, other):
                return False
            forms = self.forms.get(other.surface, ())
            if not self.homophones:
                # 듣기: 그 표기를 정답과 같은 소리로 읽을 수 있으면 쓰지 않는다. 단어장과 사전의 읽기를 모두 본다.
                heard = sound(reading)
                readings = {self.readings[other.id], *self.spelled.get(other.surface, ()), *(r for _, r in forms)}
                if any(sound(other_reading) == heard for other_reading in readings):
                    return False
            if self.readings[other.id] == reading:
                return self.homophones and not any(head in mine for head, form_reading in forms if form_reading == reading)
            # 단어장에는 다른 읽기로 적혀 있어도 그 표기를 이 읽기로도 읽으면 틀린 표기라고 할 수 없다.
            # 단어장에 그 읽기가 따로 있으면 그 단어를 위에서 따진다.
            return reading not in self.spelled.get(other.surface, ()) and not any(
                form_reading == reading for _, form_reading in forms
            )

        close = [
            other for other in gather(self.close, near(reading)) if one_apart(self.readings[other.id], reading)
        ]
        written = [
            other for other in gather(self.written, kanji_of(entry.surface))
            if len(other.surface) == len(entry.surface) and shared_end(self.readings[other.id], reading) >= 2
        ]
        tiers = (
            shuffled(self.same.get(reading, ()) if self.homophones else (), rng),
            shuffled((other for other in self.alike.get(skeleton(reading), ()) if self.readings[other.id] != reading), rng),
            shuffled(close, rng),
            shuffled(written, rng),
        )
        return take(tiers, allowed, {entry.surface})

    def options(self, entry: Entry, rng: Random) -> dict:
        return {"answer": entry.surface, "wrong": [other.surface for other in self._wrong(entry, rng)]}


class ListeningQuiz(SurfaceQuiz):
    """듣기. 읽기를 들려주고 표기를 묻는다. 오답은 표기 맞히기와 같이 읽기가 비슷한 단어의 표기이지만,
    읽기가 같은 것(交渉와 高尚)과 정답의 읽기로도 읽을 수 있는 표기는 쓰지 않는다. 들리는 것만으로는 가릴 수 없다."""

    def __init__(
        self, entries: dict[int, Entry], candidates: list[Entry], forms: dict[str, set[tuple[str, str]]],
        everyone: dict[str, list[Entry]],
    ):
        super().__init__(entries, candidates, forms, everyone, homophones=False)


def pattern_shown(pattern: str) -> str:
    """보기에 보이는 붙는 꼴. 괄호 속의 예(`する → せざる`)를 지운다. 예가 표제와 글자가 겹쳐 정답을 알려 줄 수 있다."""
    while True:
        bare = re.sub(r"[(（][^()（）]*[)）]", "", pattern)
        if bare == pattern:
            return re.sub(r"\s+", " ", bare).strip()
        pattern = bare


def pattern_key(pattern: str) -> str:
    """붙는 꼴을 견줄 꼴. 괄호 속의 예와 띄어쓰기를 지운다. `동사 ない형 (する → せざる)`와 `동사 ない형`은 같은 꼴이다."""
    return re.sub(r"\s+", "", pattern_shown(pattern))


def pattern_forms(pattern: str) -> frozenset[str]:
    """붙는 꼴에 든 꼴 하나하나. `명사, 동사 사전형`은 명사와 동사 사전형이다."""
    return frozenset(form for form in re.split(r"[,、，/·]", pattern_key(pattern)) if form)


class PatternQuiz:
    """붙는 꼴. 표현의 표제와 뜻을 보여 주고 붙는 꼴(`pattern`)을 묻는다. 오답은 다른 표현의 붙는 꼴이다.
    보기는 괄호 속의 예를 지운 꼴이다(`동사 ない형 (する → せざる)` → `동사 ない형`).

    꼴은 괄호 속의 예를 지운 것으로 견준다. 정답과 꼴이 하나라도 겹치는 것은 오답으로 쓰지 않는다.
    `명사, 동사 사전형`이 정답이면 `명사`도 맞는 답이 되어서다. 보기 넷의 꼴은 겹치지 않는다.
    """

    def __init__(self, entries: dict[int, Entry], candidates: list[Entry]):
        pool = [entry for entry in entries.values() if entry.expression and entry.pattern]
        # 꼴마다 처음 나온 글 하나. 같은 꼴을 둘 내지 않는다.
        self.by_key: dict[str, str] = {}
        for entry in pool:
            self.by_key.setdefault(pattern_key(entry.pattern), pattern_shown(entry.pattern))
        self.askable = [
            entry for entry in candidates
            if entry.expression and entry.pattern and pattern_forms(entry.pattern) and len(self._others(entry)) >= WRONG
        ]

    def _others(self, entry: Entry) -> list[str]:
        mine = pattern_forms(entry.pattern)
        return [text for key, text in sorted(self.by_key.items()) if key and not pattern_forms(text) & mine]

    def options(self, entry: Entry, rng: Random) -> dict:
        return {"answer": pattern_shown(entry.pattern), "wrong": rng.sample(self._others(entry), WRONG)}


def pair(quiz: CategoryQuiz | RelationQuiz, entry: Entry, rng: Random | None) -> tuple[Entry, list[Entry]] | None:
    """정답 하나와 오답 셋. 오답 셋을 모을 수 있는 정답이 없으면 낼 수 없는 단어다."""
    for answer in shuffled(quiz._answers(entry), rng):
        wrong = quiz._wrong(entry, answer, rng)
        if len(wrong) == WRONG:
            return answer, wrong
    return None


def card(entry: Entry) -> dict:
    return {"word_id": entry.id, "surface": entry.surface, "reading": entry.reading, "glosses": entry.glosses}


class CategoryQuiz:
    """같은 카테고리. 단어를 보여 주고 같은 카테고리의 단어를 묻는다. 오답은 카테고리가 겹치지 않는 단어다.

    오답은 카테고리가 붙은 단어에서 먼저 고른다. 카테고리가 없는 단어는 아직 붙지 않았을 뿐일 수 있어 모자랄 때만 쓴다.
    """

    def __init__(
        self, entries: dict[int, Entry], candidates: list[Entry], names: dict[int, str], everyone: dict[str, list[Entry]],
    ):
        self.names = names
        self.everyone = everyone
        self.everything = list(entries.values())
        self.pool = [entry for entry in self.everything if entry.categories]
        self.members = index(self.pool, lambda entry: entry.categories)
        self.pool_by_pos = index(self.pool, lambda entry: [pos_class(entry.pos)])
        self.everything_by_pos = index(self.everything, lambda entry: [pos_class(entry.pos)])
        self.askable = [entry for entry in candidates if entry.categories and pair(self, entry, None)]

    def _answers(self, entry: Entry) -> list[Entry]:
        return [other for other in gather(self.members, sorted(entry.categories)) if other.surface != entry.surface]

    def _wrong(self, entry: Entry, answer: Entry, rng: Random | None) -> list[Entry]:
        def allowed(other: Entry) -> bool:
            # 뜻이 같은 단어는 카테고리가 아직 붙지 않았을 뿐일 수 있다.
            return (
                not other.categories & entry.categories
                and not same_meaning(entry, other) and not same_meaning(answer, other)
            )

        kind = pos_class(answer.pos)
        tiers = (
            shuffled(self.pool_by_pos.get(kind, ()), rng), shuffled(self.pool, rng),
            shuffled(self.everything_by_pos.get(kind, ()), rng), shuffled(self.everything, rng),
        )
        return take(tiers, every_spelling(self.everyone, allowed), {entry.surface, answer.surface})

    def options(self, entry: Entry, rng: Random) -> dict:
        answer, wrong = pair(self, entry, rng)
        shared = sorted(self.names[category] for category in entry.categories & answer.categories)
        return {
            "answer": answer.surface, "wrong": [other.surface for other in wrong],
            "answer_word": card(answer), "note": ", ".join(shared),
        }


class RelationQuiz:
    """동의어와 반의어. 단어를 보여 주고 그 관계로 이어진 단어를 묻는다.

    오답은 품사가 같고 한자를 함께 쓰는 단어에서 먼저 고른다. 문제의 단어나 정답과 관계가 있는 단어,
    그 단어들과 관계가 있는 단어, 뜻이 겹치는 단어는 쓰지 않는다.
    """

    def __init__(
        self, entries: dict[int, Entry], candidates: list[Entry], kinds: tuple[str, ...],
        everyone: dict[str, list[Entry]], apart_kanji: bool = False,
    ):
        # apart_kanji이면 문제의 단어나 정답과 한자를 함께 쓰는 단어를 오답으로 쓰지 않는다(밑줄).
        self.apart_kanji = apart_kanji
        self.entries = entries
        self.everyone = everyone
        # 관계를 따라갈 때는 처리 중이거나 확인 필요인 단어도 거친다.
        self.words = {word.id: word for words in everyone.values() for word in words}
        self.kinds = set(kinds)
        # 반의어의 오답은 정답과 뜻이 같지 않으면 된다. 문제의 단어와 뜻이 비슷한 단어(減る에 減らす)는 좋은 오답이다.
        self.opposite = self.kinds == set(OPPOSITE)
        self.pool = list(entries.values())
        self.by_pos = index(self.pool, lambda entry: [pos_class(entry.pos)])
        self.by_kanji = index(self.pool, lambda entry: kanji_of(entry.surface))
        self.by_category = index(self.pool, lambda entry: entry.categories)
        self.askable = [entry for entry in candidates if pair(self, entry, None)]

    def _answers(self, entry: Entry) -> list[Entry]:
        return [
            self.entries[other] for other, kinds in entry.related.items()
            if kinds & self.kinds and other in self.entries and self.entries[other].surface != entry.surface
        ]

    def _around(self, entry: Entry) -> set[int]:
        """관계를 두 번까지 따라가 닿는 단어. 비슷한 말의 비슷한 말, 반대말의 반대말이 든다."""
        found = {entry.id, *entry.related}
        for other in entry.related:
            if other in self.words:
                found.update(self.words[other].related)
        return found

    def _wrong(self, entry: Entry, answer: Entry, rng: Random | None) -> list[Entry]:
        barred = self._around(entry) | self._around(answer)

        kanji = sorted(kanji_of(entry.surface) | kanji_of(answer.surface))

        def allowed(other: Entry) -> bool:
            if other.id in barred or same_meaning(answer, other):
                return False
            if self.apart_kanji and kanji_of(other.surface) & set(kanji):
                return False
            return self.opposite or not same_meaning(entry, other)

        kinds = sorted({pos_class(entry.pos), pos_class(answer.pos)}, key=str)
        alike = gather(self.by_pos, kinds)
        wanted = set(kinds)
        categories = sorted(entry.categories | answer.categories)
        tiers = (
            shuffled((other for other in gather(self.by_kanji, [] if self.apart_kanji else kanji)
                      if pos_class(other.pos) in wanted), rng),
            shuffled((other for other in gather(self.by_category, categories) if pos_class(other.pos) in wanted), rng),
            shuffled(alike, rng),
            shuffled(self.pool, rng),
        )
        return take(tiers, every_spelling(self.everyone, allowed), {entry.surface, answer.surface})

    def options(self, entry: Entry, rng: Random) -> dict:
        answer, wrong = pair(self, entry, rng)
        return {"answer": answer.surface, "wrong": [other.surface for other in wrong], "answer_word": card(answer)}

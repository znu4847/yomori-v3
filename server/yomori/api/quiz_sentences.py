"""비슷한 한자, 빈칸, 밑줄의 문제와 오답.

빈칸과 밑줄은 단어의 예문을 쓴다. 문장에서 그 단어가 차지한 글자(`form`)를 비우거나 밑줄을 긋는다.
확신하지 못한 예문(`unsure`)은 쓰지 않는다. 단어의 예문이 여럿이면(29) 문제를 만들 때마다 쓸 수 있는 것 가운데
하나를 고른다(`choose`). 고른 예문은 단어를 베낀 것의 `example`에 두어, 같은 단어를 다른 유형이 함께 써도 섞이지 않게 한다.
"""
from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass, replace
from random import Random
from typing import TYPE_CHECKING

from yomori.api.quiz_conjugate import VERB_CLASSES, conjugate, conjugation_class, keys_of
from yomori.api.quiz_words import (
    SIMILAR, RelationQuiz, every_spelling, gather, has_kanji, index, kanji_of, near, one_apart, pos_class, same_meaning,
    shuffled, skeleton, take,
)
from yomori.importer.readings import hiragana, is_kanji

if TYPE_CHECKING:
    from yomori.api.quiz import Entry

WRONG = 3
MASK = "□"
# 빈칸 바로 앞에 이 글자가 있으면 내지 않는다. 그 단어에 붙은 높임(お茶, ご飯)일 수 있다.
PREFIXES = "おご御"
# する명사 뒤에 이렇게 이어지면 する동사로 쓴 것이다(介在した, 加工される).
SURU = ("する", "し", "さ", "せ", "すれ", "しよ")
# 명사에 붙어도 되는 な로 시작하는 말
NOUN_NA = ("など", "なら", "なの", "なり")


@dataclass(frozen=True)
class Sentence:
    """단어의 예문. `form`은 문장에서 그 단어가 차지한 글자다."""
    sentence: str
    reading: str
    korean: str
    form: str
    unsure: bool


def parts_of(pos: str | None) -> set[str]:
    return {part.strip() for part in (pos or "").split(",") if part.strip()}


def split(example: Sentence | None) -> tuple[str, str, str] | None:
    """예문을 그 단어의 앞, 그 단어, 뒤로 가른 것. 확신하지 못한 예문이거나 그 단어가 문장에 없으면 None."""
    if example is None or example.unsure or not example.form:
        return None
    at = example.sentence.find(example.form)
    if at < 0:
        return None
    return example.sentence[:at], example.form, example.sentence[at + len(example.form):]


def placed(entry: Entry) -> tuple[str, str, str] | None:
    """고른 예문(`entry.example`)을 가른 것."""
    return split(entry.example)


def choose(entry: Entry, rng: Random | None) -> Iterator[Entry]:
    """그 단어를 쓸 수 있는 예문 하나씩으로 베낀 것. 차례는 `rng`로 섞는다(없으면 예문의 차례다)."""
    usable = [example for example in entry.examples if split(example)]
    if rng is not None:
        usable = rng.sample(usable, len(usable))
    for example in usable:
        yield replace(entry, example=example)


def sentence_card(entry: Entry) -> dict:
    before, form, after = placed(entry)
    return {"before": before, "form": form, "after": after, "reading": entry.example.reading, "korean": entry.example.korean}


def _joined(char: str) -> bool:
    """그 단어와 붙어 다른 말을 이룰 수 있는 글자. 工場長, 大工場, 第三者처럼 바꿔 넣으면 낯선 말이 된다."""
    return is_kanji(char) or char == "々" or ("ァ" <= char <= "ヿ")


def _transitivity_tags(tags: set[str]) -> set[str]:
    return tags & {"vt", "vi"}


Fill = Callable[["Entry"], "str | None"]


def blank_fill(entry: Entry) -> Fill | None:
    """빈칸에 다른 단어를 넣는 법. 넣을 수 없는 단어에는 None을 낸다. 정답의 자리를 쓸 수 없으면 None이다.

    - 동사와 い형용사는 사전의 품사로 활용의 종류를 정하고, 정답과 같은 꼴로 활용한다. 동사는 정답이
      자동사이면 자동사인 것만, 타동사이면 타동사인 것만 넣는다(を를 받는지가 문장에 맞아야 한다)
    - 그 밖에는 문장의 꼴이 표기와 같은 것만 낸다. 뒤에 する가 이어지면 する동사만(자동사, 타동사도 같게),
      な나 に가 이어지는 な형용사에는 な형용사만, 그 밖에는 명사만 넣는다
    - 넣는 단어는 정답과 품사(크게 가른 것)가 같다
    """
    where = placed(entry)
    if where is None:
        return None
    before, form, after = where
    if before and (_joined(before[-1]) or before[-1] in PREFIXES):
        return None
    if after and _joined(after[0]):
        return None
    kind = pos_class(entry.pos)
    parts = parts_of(entry.pos)

    if kind in ("동사", "い형용사"):
        conjugation = conjugation_class(entry.tags)
        if conjugation is None or (kind == "동사") != (conjugation in VERB_CLASSES):
            return None
        keys = keys_of(entry.surface, conjugation, form)
        if not keys:
            return None
        transitivity = _transitivity_tags(entry.tags)
        # 자동사인지 타동사인지 모르면 を를 받는 문장에 맞는지 알 수 없다.
        if kind == "동사" and not transitivity:
            return None

        def fill(other: Entry) -> str | None:
            if pos_class(other.pos) != kind or not has_kanji(other.surface):
                return None
            theirs = conjugation_class(other.tags)
            if theirs is None or (kind == "동사") != (theirs in VERB_CLASSES):
                return None
            if kind == "동사" and not transitivity <= _transitivity_tags(other.tags):
                return None
            return conjugate(other.surface, theirs, keys)
        return fill

    if form != entry.surface:
        return None
    if "する동사" in parts and after.startswith(SURU):
        if not parts & {"자동사", "타동사"}:
            return None
        needs = {"する동사"} | (parts & {"자동사", "타동사"})
    elif "な형용사" in parts and (after.startswith("に") or (after.startswith("な") and not after.startswith(NOUN_NA))):
        needs = {"な형용사"}
    elif "명사" in parts:
        needs = {"명사"}
    elif "な형용사" in parts:
        needs = {"な형용사"}
    else:
        return None

    def fill_word(other: Entry) -> str | None:
        if pos_class(other.pos) != kind or not has_kanji(other.surface) or not needs <= parts_of(other.pos):
            return None
        return other.surface
    return fill_word


def _in_korean(other: Entry, korean: str) -> bool:
    """그 단어의 뜻이 예문의 한국어 뜻에 그대로 들어 있는가. 한 글자 뜻(소, 산)은 다른 말 속에도 있어 보지 않는다."""
    return any(len(key) >= 2 and key in korean for key in other.gloss_keys)


class BlankQuiz:
    """빈칸. 예문에서 그 단어의 자리를 비우고 들어갈 단어를 묻는다. 예문의 한국어 뜻을 함께 보여 준다.

    오답은 문장에 넣었을 때 문법으로는 맞는(`blank_fill`) 다른 단어다. 읽기가 정답과 같거나 비슷한 단어(탁음, 장음,
    촉음만 다르거나 한 글자만 다른 것)를 먼저 쓰고, 그다음 품사가 같은 아무 단어다. 정답과 뜻이 같은 단어, 관계를
    두 번까지 따라가 닿는 단어, 카테고리가 겹치는 단어, 뜻이 예문의 한국어 뜻에 들어 있는 단어, 정답과 한자를 함께
    쓰는 단어는 쓰지 않는다. 한자를 함께 쓰는 단어에는 区分과 区別, 細工와 加工, 凡才와 凡人처럼 뜻이 가까운 것이
    많고 사전의 뜻으로도 가려지지 않는다.

    한국어 뜻을 보여 주는 것은 정답을 하나로 하려는 것이다. 문장만으로는 王子와 王女, 工学와 工芸처럼 오답도
    문장에 맞는 문제가 많다. 한국어 뜻이 있으면 정답과 뜻이 다른 오답은 맞지 않는다.
    """

    def __init__(
        self, entries: dict[int, Entry], candidates: list[Entry], everyone: dict[str, list[Entry]], rng: Random | None = None,
    ):
        self.everyone = everyone
        self.words = {word.id: word for words in everyone.values() for word in words}
        self.pool = list(entries.values())
        self.readings = {entry.id: hiragana(entry.reading) for entry in self.pool}
        self.by_skeleton = index(self.pool, lambda entry: [skeleton(self.readings[entry.id])])
        self.by_near = index(self.pool, lambda entry: near(self.readings[entry.id]))
        self.by_pos = index(self.pool, lambda entry: [pos_class(entry.pos)])
        # 단어마다 예문을 섞어 차례로 대어 보고, 빈칸을 만들 수 있고 오답이 셋 나오는 첫 예문을 쓴다.
        self.fills = {}
        self.askable = []
        for entry in candidates:
            for trial in choose(entry, rng):
                fill = blank_fill(trial)
                if fill is None:
                    continue
                self.fills[entry.id] = fill
                if len(self._wrong(trial, None)) == WRONG:
                    self.askable.append(trial)
                    break
                del self.fills[entry.id]

    def _around(self, entry: Entry) -> set[int]:
        found = {entry.id, *entry.related}
        for other in entry.related:
            if other in self.words:
                found.update(self.words[other].related)
        return found

    def _wrong(self, entry: Entry, rng: Random | None) -> list[tuple[Entry, str]]:
        fill = self.fills[entry.id]
        barred = self._around(entry)
        form = entry.example.form

        korean = entry.example.korean

        kanji = kanji_of(entry.surface)

        def meaning_apart(other: Entry) -> bool:
            return (
                other.id not in barred and not same_meaning(entry, other) and not other.categories & entry.categories
                and not _in_korean(other, korean) and not kanji & kanji_of(other.surface)
            )

        spelled = every_spelling(self.everyone, meaning_apart)
        filled: dict[int, str | None] = {}

        def allowed(other: Entry) -> bool:
            if other.id not in filled:
                filled[other.id] = fill(other)
            return filled[other.id] not in (None, form) and spelled(other)

        kind = pos_class(entry.pos)
        reading = hiragana(entry.reading)
        sounding = [
            other for other in gather(self.by_skeleton, [skeleton(reading)]) + gather(self.by_near, sorted(near(reading)))
            if pos_class(other.pos) == kind and (
                skeleton(self.readings[other.id]) == skeleton(reading) or one_apart(self.readings[other.id], reading)
            )
        ]
        tiers = (shuffled(sounding, rng), shuffled(self.by_pos.get(kind, ()), rng))
        return [(other, filled[other.id]) for other in take(tiers, allowed, {entry.surface})]

    def options(self, entry: Entry, rng: Random) -> dict:
        return {
            "answer": entry.example.form, "wrong": [text for _, text in self._wrong(entry, rng)],
            "sentence": sentence_card(entry),
        }


class UnderlineQuiz:
    """밑줄. 예문에서 그 단어에 밑줄을 긋고 뜻이 가장 가까운 단어를 묻는다. 정답과 오답은 동의어(`RelationQuiz`)와 같되,
    문제의 단어나 정답과 한자를 함께 쓰는 단어는 오답으로 쓰지 않는다(衰亡에 衰退). 한국어 뜻을 고른 뒤에야 보여 주므로
    뜻이 가까운 오답을 가려 줄 것이 없다."""

    def __init__(
        self, entries: dict[int, Entry], candidates: list[Entry], everyone: dict[str, list[Entry]], rng: Random | None = None,
    ):
        # 밑줄은 예문의 꼴을 따지지 않는다. 쓸 수 있는 예문 가운데 하나를 섞어 고른다.
        chosen = [trial for entry in candidates if (trial := next(choose(entry, rng), None)) is not None]
        self.relations = RelationQuiz(entries, chosen, SIMILAR, everyone, apart_kanji=True)
        self.askable = self.relations.askable

    def options(self, entry: Entry, rng: Random) -> dict:
        return {**self.relations.options(entry, rng), "sentence": sentence_card(entry)}


class KanjiQuiz:
    """비슷한 한자. 단어의 한자 하나를 □로 가리고 읽기와 뜻을 보여 준다. 보기는 맞는 한자와 형태가 비슷한 한자 셋이다.

    오답의 한자는 단어장에 있는 한자다. 바꿔 넣은 표기를 정답의 읽기로 읽는 말이 단어장이나 사전(JMdict)에 있으면
    쓰지 않는다(그 표기도 맞는 답이 된다).
    """

    def __init__(
        self, candidates: list[Entry], everyone: dict[str, list[Entry]], similar: dict[str, list[str]], known: set[str],
        readable: Callable[[list[str]], dict[str, set[tuple[str, str]]]],
    ):
        # readable은 표기마다 사전의 (표제어, 읽기)를 준다.
        self.choices: dict[int, list[tuple[int, list[str]]]] = {}
        pending: list[tuple[Entry, int, list[tuple[str, str]]]] = []
        for entry in candidates:
            if not entry.glosses:
                continue
            for at, char in enumerate(entry.surface):
                if not is_kanji(char):
                    continue
                others = [
                    other for other in similar.get(char, ())
                    if other in known and other != char and other not in entry.surface
                ]
                if len(others) >= WRONG:
                    pending.append((entry, at, [(other, entry.surface[:at] + other + entry.surface[at + 1:]) for other in others]))
        forms = readable(sorted({surface for _, _, made in pending for _, surface in made} | {entry.surface for entry, _, _ in pending}))
        for entry, at, made in pending:
            reading = hiragana(entry.reading)
            mine = {head for head, form_reading in forms.get(entry.surface, ()) if form_reading == reading}

            def wrong(surface: str) -> bool:
                if any(hiragana(word.reading) == reading for word in everyone.get(surface, ())):
                    return False
                return not any(form_reading == reading or head in mine for head, form_reading in forms.get(surface, ()))

            others = [other for other, surface in made if wrong(surface)]
            if len(others) >= WRONG:
                self.choices.setdefault(entry.id, []).append((at, others))
        self.askable = [entry for entry in candidates if entry.id in self.choices]

    def options(self, entry: Entry, rng: Random) -> dict:
        at, others = rng.choice(self.choices[entry.id])
        # 닮은 순서로 앞의 다섯 가운데 셋을 고른다.
        wrong = rng.sample(others[:5], WRONG)
        return {"answer": entry.surface[at], "wrong": wrong, "masked": entry.surface[:at] + MASK + entry.surface[at + 1:]}


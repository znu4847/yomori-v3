"""읽기 맞히기의 오답. 정답의 읽기에서 탁음, 장음, 촉음을 바꿔 만든다.

바꿀 곳 둘을 골라 한 곳만 바꾼 것 둘과 두 곳을 다 바꾼 것 하나를 낸다.
보기 넷이 두 곳의 조합이 되므로 보기끼리 견주어서는 정답을 알 수 없다.
"""
import re
from collections.abc import Collection
from itertools import combinations
from random import Random
from typing import NamedTuple

from yomori.importer.readings import AFTER_SOKUON as SOKUON_NEXT
from yomori.importer.readings import Reading, candidates, hiragana, is_kana, is_kanji, sound_changed


class Edit(NamedTuple):
    kind: str  # "탁음", "장음", "촉음". 한자 하나의 읽기를 바꾼 것은 "다른 음", "음훈"이다.
    start: int
    end: int
    text: str


COLUMNS = {
    "a": "あかがさざただなはばぱまやらわゃ",
    "i": "いきぎしじちぢにひびぴみり",
    "u": "うくぐすずつづぬふぶぷむゆるゅ",
    "e": "えけげせぜてでねへべぺめれ",
    "o": "おこごそぞとどのほぼぽもよろをょ",
}
VOWEL = {kana: vowel for vowel, kanas in COLUMNS.items() for kana in kanas}

CLEAR = "かきくけこさしすせそたちつてとはひふへほ"
VOICED = "がぎぐげござじずぜぞだぢづでどばびぶべぼ"
HALF = dict(zip("はひふへほ", "ぱぴぷぺぽ"))
TO_VOICED = dict(zip(CLEAR, VOICED))
TO_CLEAR = dict(zip(VOICED, CLEAR))
FROM_HALF = {half: clear for clear, half in HALF.items()}
# 촉음 뒤에 오는 소리. は행은 っ 뒤에서 ぱ행이 되므로 뺀다.
AFTER_SOKUON = "かきくけこさしすせそたちつてとぱぴぷぺぽ"
# 음의 끝에 오는 글자
TAILS = "いうくきつち"
UNNATURAL = (
    re.compile(f"っ[{VOICED}]"),
    re.compile(f"(?<![っん])[{''.join(HALF.values())}]"),
)
# 한자의 읽기를 바꾼 것(`swaps`)에만 더 보는 것. っ 뒤에는 か, さ, た, ぱ행만 온다(立夏 りっか → りっなつ).
# 탁음, 장음, 촉음만 바꾼 것에는 걸지 않는다. 12가 정한 오답이 그대로 나오게 한다.
SWAP_UNNATURAL = re.compile(f"っ(?![{AFTER_SOKUON}{VOICED}])")


def _is_long_mark(reading: str, index: int) -> bool:
    """앞 글자의 소리를 늘이는 글자인가. こう의 う, せい의 い, おお의 둘째 お, ー."""
    if index == 0:
        return False
    char, before = reading[index], VOWEL.get(reading[index - 1])
    return (
        char == "ー"
        or (char == "う" and before in ("o", "u"))
        or (char == "い" and before == "e")
        or (char == "お" and before == "o")
    )


def _is_tail(reading: str, index: int, begin: int) -> bool:
    """앞 글자에 붙어 한자 하나의 음을 끝내는 글자일 수 있는가. かい의 い, こく의 く.

    begin은 한자가 읽히는 자리의 처음이다. 그 앞은 표기에 적힌 가나이므로 음의 끝이 될 수 없다.
    """
    return index > begin and reading[index] in TAILS and reading[index - 1] in VOWEL


def _natural(wrong: str, answer: str, swapped: bool = False) -> bool:
    """바꿔서 일본어에 없는 꼴이 되지 않았는가. っ 뒤의 탁음(けっでん), っ이나 ん이 없는 ぱ행(いぱん).
    swapped이면 っ 뒤의 な행 같은 것(りっなつ)도 본다."""
    patterns = (*UNNATURAL, SWAP_UNNATURAL) if swapped else UNNATURAL
    return all(bool(pattern.search(answer)) or not pattern.search(wrong) for pattern in patterns)


def kanji_spans(surface: str, reading: str) -> list[tuple[int, int]]:
    """읽기에서 한자가 읽히는 자리. 표기에 적힌 가나(送り仮名)는 바꾸지 않으려고 가른다."""
    pattern, kanji_run = "", False
    for char in surface:
        if is_kana(char):
            pattern += re.escape(hiragana(char))
            kanji_run = False
        elif not kanji_run:
            pattern += "(.+?)"
            kanji_run = True
    folded = hiragana(reading)
    match = re.fullmatch(pattern, folded) if len(folded) == len(reading) else None
    if match is None:
        return [(0, len(reading))]
    return [match.span(group) for group in range(1, (match.lastindex or 0) + 1)]


def edits(surface: str, reading: str, on_only: bool) -> list[Edit]:
    """한 곳을 바꾸는 방법 전부.

    글자를 넣는 것(こ → こう, かこ → かっこ)은 모든 한자를 음으로 읽는 단어(on_only)에만 한다.
    훈으로 읽는 단어에 넣으면 つる → つうる처럼 일본어 같지 않은 것이 나온다.
    """
    found = []
    for begin, end in kanji_spans(surface, reading):
        for index in range(begin, end):
            char = reading[index]
            before = reading[index - 1] if index else ""
            after = reading[index + 1] if index + 1 < len(reading) else ""
            tail = _is_tail(reading, index, begin)
            # 넣는 것은 한자가 읽히는 자리의 안쪽이나 읽기의 맨 끝에만 한다.
            can_insert = on_only and not tail and (index + 1 < end or end == len(reading))

            # 탁음. ぢ, づ는 만들지 않는다. 음의 끝(こく의 く)과 っ의 뒤는 흐리지 않는다. ぱ행은 っ, ん 뒤에서만 만든다.
            if char in TO_VOICED and char not in "ちつ" and not tail and before != "っ":
                found.append(Edit("탁음", index, index + 1, TO_VOICED[char]))
            if char in TO_CLEAR:
                found.append(Edit("탁음", index, index + 1, TO_CLEAR[char]))
            if char in FROM_HALF:
                found.append(Edit("탁음", index, index + 1, FROM_HALF[char]))
                if before != "っ":
                    found.append(Edit("탁음", index, index + 1, TO_VOICED[FROM_HALF[char]]))
            if TO_CLEAR.get(char, char) in HALF and before and before in "っん":
                found.append(Edit("탁음", index, index + 1, HALF[TO_CLEAR.get(char, char)]))

            # 장음. 늘이는 글자를 빼거나, 늘일 수 있는 자리에 넣는다.
            if _is_long_mark(reading, index):
                found.append(Edit("장음", index, index + 1, ""))
            elif can_insert and not (after and after in "ーんっくきつち"):
                if VOWEL.get(char) in ("o", "u") and char != "う" and not (after and after in "うおいゃゅょ"):
                    found.append(Edit("장음", index + 1, index + 1, "う"))
                if VOWEL.get(char) == "e" and after != "い":
                    found.append(Edit("장음", index + 1, index + 1, "い"))

            # 촉음. っ을 빼거나 つ로 되돌리고, っ이 될 수 있는 자리에 넣는다.
            if char == "っ":
                found.append(Edit("촉음", index, index + 1, ""))
                found.append(Edit("촉음", index, index + 1, "つ"))
            elif on_only and after and after in AFTER_SOKUON and index + 1 < end:
                if tail and (char == "つ" or (char == "く" and after in "かきくけこ")):
                    found.append(Edit("촉음", index, index + 1, "っ"))
                elif can_insert and char in VOWEL and not (
                    # さく의 く처럼 앞 글자의 음을 끝내는 글자 앞에는 넣지 않는다. ちきゅう의 き는 새 음의 첫 글자다.
                    after in "くきつち" and reading[index + 2:index + 3] not in tuple("ゃゅょ")
                ):
                    found.append(Edit("촉음", index + 1, index + 1, "っ"))
    return found


def _apply(reading: str, changes: tuple[Edit, ...]) -> str:
    for edit in sorted(changes, key=lambda edit: edit.start, reverse=True):
        reading = reading[:edit.start] + edit.text + reading[edit.end:]
    return reading


class Segment(NamedTuple):
    """읽기에서 한자 하나가 차지한 자리."""
    char: str
    start: int
    end: int
    kind: str  # "음독", "훈독"
    followed_by_kana: bool


def segments(surface: str, reading: str, readings: dict[str, list[Reading]]) -> list[Segment] | None:
    """읽기를 한자마다 가른다. 모든 한자가 사전의 음이나 훈(소리가 바뀐 꼴도)으로 읽혀야 하고, 가르는 법이 하나여야 한다.

    大人(おとな)처럼 한자마다 가를 수 없는 단어, 가르는 법이 둘 이상인 단어는 None이다.
    """
    reading = hiragana(reading)
    paths: dict[int, list[list[Segment]]] = {0: [[]]}
    previous = ""
    for index, char in enumerate(surface):
        following = surface[index + 1:index + 2]
        followed = bool(following) and is_kana(following)
        if char == "々":
            char = previous
        nexts: dict[int, list[list[Segment]]] = {}
        for start, made in paths.items():
            if is_kana(char):
                kana = hiragana(char)
                if reading.startswith(kana, start):
                    nexts.setdefault(start + len(kana), []).extend(made)
                continue
            if not is_kanji(char):
                return None
            last = index == len(surface) - 1
            options = set()
            for kana, kind in candidates(char, followed, readings.get(char, [])):
                options.add((kana, kind))
                for changed, geminated in sound_changed(kana, kind, reading[start - 1:start], last):
                    if not geminated or reading[start + len(changed):start + len(changed) + 1] in SOKUON_NEXT:
                        options.add((changed, kind))
            for kana, kind in options:
                if kana and reading.startswith(kana, start):
                    end = start + len(kana)
                    segment = Segment(char, start, end, kind, followed)
                    nexts.setdefault(end, []).extend([*path, segment] for path in made)
        # 가르는 법이 너무 많아지면 하나로 정할 수 없다.
        paths = {end: made for end, made in nexts.items() if made}
        if sum(len(made) for made in paths.values()) > 8:
            return None
        if not is_kana(surface[index]):
            previous = char
    found = {tuple(path) for path in paths.get(len(reading), [])}
    return list(found.pop()) if len(found) == 1 else None


def swaps(
    surface: str, reading: str, readings: dict[str, list[Reading]], choices: dict[str, list[Reading]],
) -> list[Edit]:
    """한자 하나의 읽기를 그 한자의 다른 읽기로 바꾸는 방법. 会 かい → え(다른 음), 話 わ → はなし(음훈).

    readings는 읽기를 한자마다 가르는 데 쓰는 읽기이고, choices는 바꿔 넣을 읽기다.
    음으로 읽은 한자는 다른 음이나 훈으로, 훈으로 읽은 한자는 음으로 바꾼다.
    뒤에 가나가 붙은 한자(逃げ, 向き)는 바꾸지 않는다. 음에는 送り仮名가 붙지 않아 とうげさる 같은 것이 나온다.
    """
    found = []
    for segment in segments(surface, reading, readings) or []:
        if segment.followed_by_kana:
            continue
        actual = reading[segment.start:segment.end]
        for kana, kind in sorted(candidates(segment.char, segment.followed_by_kana, choices.get(segment.char, []))):
            if kana == actual or not kana:
                continue
            if segment.kind == "음독":
                found.append(Edit("다른 음" if kind == "음독" else "음훈", segment.start, segment.end, kana))
            elif kind == "음독":
                found.append(Edit("음훈", segment.start, segment.end, kana))
    return found


SWAPS = ("다른 음", "음훈")


def _combinable(first: Edit, second: Edit) -> bool:
    if first.end > second.start or first.start == second.start:
        return False
    # 한자의 읽기를 통째로 바꾼 뒤에는 그 끝 글자를 늘이지 않는다(かい → え에 う를 넣지 않는다).
    return not (first.kind in SWAPS and second.start == second.end == first.end)


def _pairs(
    surface: str, reading: str, on_only: bool, taken: Collection[str], extra: Collection[Edit] = (),
) -> list[tuple[tuple[Edit, Edit], list[str]]]:
    """함께 쓸 수 있는 두 곳과 그것으로 만든 오답 셋. taken은 오답으로 쓰면 안 되는 읽기다.

    extra는 한자의 읽기를 바꾸는 것(`swaps`)이다. 탁음, 장음, 촉음만으로 만들 수 없을 때만 쓴다.
    """
    found = _combine(sorted(edits(surface, reading, on_only), key=lambda edit: edit.start), reading, taken)
    if found or not extra:
        return found
    every = sorted([*edits(surface, reading, on_only), *extra], key=lambda edit: (edit.start, edit.end))
    return _combine(every, reading, taken)


def _combine(every: list[Edit], reading: str, taken: Collection[str]) -> list[tuple[tuple[Edit, Edit], list[str]]]:
    found = []
    for first, second in combinations(every, 2):
        if not _combinable(first, second):
            continue
        wrong = [_apply(reading, (first,)), _apply(reading, (second,)), _apply(reading, (first, second))]
        swapped = first.kind in SWAPS or second.kind in SWAPS
        if len({reading, *wrong}) == 4 and not taken & set(wrong) and all(_natural(item, reading, swapped) for item in wrong):
            found.append(((first, second), wrong))
    return found


def can_make(surface: str, reading: str, on_only: bool, taken: Collection[str], extra: Collection[Edit] = ()) -> bool:
    return bool(_pairs(surface, reading, on_only, set(taken), extra))


def wrong_readings(
    surface: str, reading: str, on_only: bool, taken: Collection[str], rng: Random, extra: Collection[Edit] = (),
) -> list[str] | None:
    """오답 셋. 만들 수 없으면 None."""
    pairs = _pairs(surface, reading, on_only, set(taken), extra)
    if not pairs:
        return None
    # 종류가 다른 두 곳을 먼저 쓴다. 탁음만 둘인 문제가 줄어든다.
    mixed = [pair for pair in pairs if pair[0][0].kind != pair[0][1].kind]
    return rng.choice(mixed or pairs)[1]

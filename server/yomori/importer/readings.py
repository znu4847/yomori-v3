from collections.abc import Sequence

Reading = tuple[str, str, str]

KATAKANA = {
    n: chr(n - 0x60)
    for start, end in ((0x30A1, 0x30F6), (0x30FD, 0x30FE))
    for n in range(start, end + 1)
}
KATAKANA.update(str.maketrans({
    "ヷ": "わ゙", "ヸ": "ゐ゙", "ヹ": "ゑ゙", "ヺ": "を゙", "ヿ": "こと",
}))


def is_kana(char: str) -> bool:
    return "\u3041" <= char <= "\u309f" or ("\u30a1" <= char <= "\u30ff" and char != "・")


def kana_only(text: str) -> bool:
    return bool(text) and all(is_kana(char) for char in text)


def is_kanji(char: str) -> bool:
    return (
        "\u4e00" <= char <= "\u9fff"
        or "\u3400" <= char <= "\u4dbf"
        or "\uf900" <= char <= "\ufaff"
        or "\U00020000" <= char <= "\U0003ffff"
    )


def hiragana(text: str) -> str:
    return text.translate(KATAKANA)


VOICED = str.maketrans("かきくけこさしすせそたちつてとはひふへほ", "がぎぐげござじずぜぞだぢづでどばびぶべぼ")
HALF_VOICED = str.maketrans("はひふへほ", "ぱぴぷぺぽ")
# 促音 뒤에 올 수 있는 소리(か, さ, た, は, ぱ행)
AFTER_SOKUON = set("かきくけこさしすせそたちつてとはひふへほぱぴぷぺぽ")


def sound_changed(kana: str, kind: str, before: str, last: bool) -> list[tuple[str, bool]]:
    """소리가 바뀐 꼴. 둘째 값은 促音化한 꼴인가이다.

    連濁은 단어의 첫머리가 아닐 때 첫 소리가 흐려지는 것이다(かいしゃ → がいしゃ).
    は행은 っ이나 ん 뒤에서 ぱ행도 된다(はつ → ぱつ).
    促音化는 음의 끝 つ, ち, く, き가 っ으로 바뀌는 것이다(がく → がっ). 단어의 마지막 글자에는 없다.
    """
    heads = []
    if before:
        if (voiced := kana.translate(VOICED)[0] + kana[1:]) != kana:
            heads.append(voiced)
        if before in "っん" and (half := kana.translate(HALF_VOICED)[0] + kana[1:]) != kana:
            heads.append(half)
    forms = [(head, False) for head in heads]
    if kind == "음독" and not last and len(kana) > 1 and kana[-1] in "つちくき":
        forms.extend((head[:-1] + "っ", True) for head in [kana, *heads])
    return forms


def candidates(char: str, followed_by_kana: bool, readings: Sequence[Reading]) -> set[tuple[str, str]]:
    result = set()
    for kind, reading, surface in readings:
        reading = hiragana(reading)
        if kind == "음":
            result.add((reading, "음독"))
        elif surface == char:
            result.add((reading, "훈독"))
        elif followed_by_kana and surface.startswith(char) and kana_only(surface[1:]):
            suffix = hiragana(surface[1:])
            if len(reading) > len(suffix) and reading.endswith(suffix):
                result.add((reading[:-len(suffix)], "훈독"))
    return result


def infer_reading_types(
    surface: str, reading: str, readings: dict[str, list[Reading]], *, changes: bool = False,
) -> dict[int, str]:
    if not kana_only(reading) or not all(is_kana(char) or is_kanji(char) or char == "々" for char in surface):
        return {}

    reading = hiragana(reading)
    # 같은 위치에서 같은 길이까지 읽은 맞춤은 최고 점수와 공통 종류만 남긴다.
    matches: dict[int, tuple[int, dict[int, str]]] = {0: (0, {})}
    for index, char in enumerate(surface):
        following = surface[index + 1:index + 2]
        known = candidates(char, kana_only(following), readings.get(char, [])) if is_kanji(char) else set()
        next_matches: dict[int, tuple[int, dict[int, str]]] = {}
        for start, (score, agreed) in matches.items():
            if is_kana(char):
                kana = hiragana(char)
                options = [(start + len(kana), None)] if reading.startswith(kana, start) else []
            else:
                options = [(end, None) for end in range(start + 1, len(reading) + 1)]
                options.extend(
                    (start + len(kana), kind) for kana, kind in known
                    if reading.startswith(kana, start)
                )
                if changes:
                    last = index == len(surface) - 1
                    for kana, kind in known:
                        for form, geminated in sound_changed(kana, kind, reading[start - 1:start], last):
                            end = start + len(form)
                            if reading.startswith(form, start) and (
                                not geminated or reading[end:end + 1] in AFTER_SOKUON
                            ):
                                options.append((end, kind))
            for end, kind in options:
                total = score + (kind is not None)
                types = agreed if kind is None else {**agreed, index: kind}
                previous = next_matches.get(end)
                if previous is None or total > previous[0]:
                    next_matches[end] = total, types
                elif total == previous[0]:
                    next_matches[end] = total, {
                        position: value for position, value in types.items()
                        if previous[1].get(position) == value
                    }
        matches = next_matches
    return matches.get(len(reading), (0, {}))[1]

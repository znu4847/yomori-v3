"""비슷한 음독. 같은 음독과, 탁음·반탁음·장음·촉음만 다른 음독이다. 그 밖으로는 넓히지 않는다."""

# 탁음과 반탁음을 뗀다. ハン, バン, パン은 모두 ハン이다.
_PLAIN = str.maketrans(
    "ガギグゲゴザジズゼゾダヂヅデドバビブベボパピプペポヴ",
    "カキクケコサシスセソタチツテトハヒフヘホハヒフヘホウ",
)
# 장음을 뗀다. オ단과 ウ단 뒤의 ウ(コウ와 コ, ユウ와 ユ), エ단 뒤의 イ(セイ와 セ)다.
_O_OR_U = set("オコソトノホモヨロョウクスツヌフムユルュ")
_E = set("エケセテネヘメレ")
# 촉음이 되는 끝소리. ガク와 ガッ, ハツ와 ハッ이다.
_SOKUON_FROM = set("ツチクキ")


def _plain(reading: str) -> str:
    reading = reading.translate(_PLAIN)
    if len(reading) > 1 and (
        (reading[-1] == "ウ" and reading[-2] in _O_OR_U) or (reading[-1] == "イ" and reading[-2] in _E)
    ):
        reading = reading[:-1]
    return reading


def similar(first: str, second: str) -> bool:
    first, second = _plain(first), _plain(second)
    if first == second:
        return True
    # 촉음은 한쪽이 ッ로 끝나고 다른 쪽이 그 자리에 ツ, チ, ク, キ가 있을 때만이다. ハク와 ハツ는 비슷하지 않다.
    for short, full in ((first, second), (second, first)):
        if short.endswith("ッ") and len(short) == len(full) and short[:-1] == full[:-1] and full[-1] in _SOKUON_FROM:
            return True
    return False


def matching(own: list[str], other: list[str]) -> list[str]:
    """`own` 가운데 `other`의 어느 음독과 비슷한 것. `own`의 순서다."""
    return [reading for reading in own if any(similar(reading, each) for each in other)]

"""빈칸 문제에서 오답을 정답과 같은 꼴로 활용한다.

예문의 `form`(문장에서 그 단어가 차지한 글자)이 정답의 어느 꼴인지 아래의 꼴 목록에서 찾고, 오답을 그 꼴로 만든다.
꼴은 사전(JMdict)의 품사로 가른 활용의 종류(五段의 행, 一段, い형용사)로 만든다. 종류를 하나로 정할 수 없는 단어,
목록에 없는 꼴, 오답의 꼴이 하나로 정해지지 않는 경우는 만들지 않는다. 틀린 일본어를 보기로 내지 않으려는 것이다.
"""
from collections.abc import Iterable

# 五段의 끝 글자와 그 행의 あ, い, え, お단
GODAN = {
    "v5u": "うわいえお", "v5k": "くかきけこ", "v5g": "ぐがぎげご", "v5s": "すさしせそ", "v5t": "つたちてと",
    "v5n": "ぬなにねの", "v5b": "ぶばびべぼ", "v5m": "むまみめも", "v5r": "るらりれろ", "v5k-s": "くかきけこ",
}
# て꼴. 行く(v5k-s)는 行って다.
TE = {"v5u": "って", "v5t": "って", "v5r": "って", "v5k": "いて", "v5k-s": "って", "v5g": "いで",
      "v5n": "んで", "v5b": "んで", "v5m": "んで", "v5s": "して"}
VERB_CLASSES = {*GODAN, "v1"}
ADJECTIVE_CLASSES = {"adj-i"}
# 활용이 불규칙하거나 드문 것(ある, 問う, くれる, 来る, する, いい)은 다루지 않는다. 이것이 붙은 단어는 내지 않는다.
IRREGULAR = {"v5r-i", "v5u-s", "v5aru", "v1-s", "vk", "vs-i", "vs-s", "vz", "adj-ix"}

# 꼴마다 붙는 것. 바탕(て꼴의 て, た꼴의 た는 바탕에 든다) 뒤에 이것이 그대로 붙는다.
AFTER_TE = (
    "", "いる", "いた", "いない", "いなかった", "います", "いました", "いません", "いて", "ある", "あった",
    "しまう", "しまった", "おく", "おいた", "みる", "みた", "きた", "いく", "いった", "くる", "ください",
    "も", "から",
)
VERB_FORMS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("dict", ("",)),
    ("polite", ("ます", "ました", "ません", "ませんでした", "ましょう", "たい", "たかった", "たくない", "ながら")),
    ("negative", ("ない", "なかった", "なくて", "なく", "ず", "ずに", "ないで", "なければ")),
    ("te", AFTER_TE),
    ("ta", ("", "ら", "り")),
    ("conditional", ("",)),
    ("volitional", ("",)),
    # 받는 꼴, 시키는 꼴, 할 수 있는 꼴은 一段처럼 활용한다.
    ("passive", ("る", "た", "て", "ない", "なかった", "ている", "ていた", "ます", "ました")),
    ("causative", ("る", "た", "て", "ない", "なかった", "ている", "ていた", "ます", "ました")),
    ("potential", ("る", "た", "て", "ない", "なかった", "ている", "ていた", "ます", "ました")),
)
ADJECTIVE_FORMS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("dict", ("",)),
    ("ku", ("", "て", "ない", "なかった", "なる", "なった", "なって", "ありません")),
    ("katta", ("",)),
    ("kereba", ("",)),
)


def conjugation_class(tags: Iterable[str]) -> str | None:
    """사전의 품사에서 활용의 종류 하나. 둘 이상이거나 다루지 않는 것이면 None."""
    tags = set(tags)
    if tags & IRREGULAR:
        return None
    found = tags & (VERB_CLASSES | ADJECTIVE_CLASSES)
    return next(iter(found)) if len(found) == 1 else None


def _verb_bases(surface: str, kind: str) -> dict[str, str] | None:
    if kind == "v1":
        if not surface.endswith("る"):
            return None
        stem = surface[:-1]
        return {
            "dict": surface, "polite": stem, "negative": stem, "te": stem + "て", "ta": stem + "た",
            "conditional": stem + "れば", "volitional": stem + "よう", "passive": stem + "られ",
            "causative": stem + "させ", "potential": stem + "られ",
        }
    row = GODAN[kind]
    if not surface.endswith(row[0]):
        return None
    stem = surface[:-1]
    te = stem + TE[kind]
    return {
        "dict": surface, "polite": stem + row[2], "negative": stem + row[1], "te": te,
        "ta": te[:-1] + ("だ" if te.endswith("で") else "た"),
        "conditional": stem + row[3] + "ば", "volitional": stem + row[4] + "う", "passive": stem + row[1] + "れ",
        "causative": stem + row[1] + "せ", "potential": stem + row[3],
    }


def _adjective_bases(surface: str) -> dict[str, str] | None:
    if not surface.endswith("い") or len(surface) < 2:
        return None
    stem = surface[:-1]
    return {"dict": surface, "ku": stem + "く", "katta": stem + "かった", "kereba": stem + "ければ"}


def forms(surface: str, kind: str) -> dict[tuple[str, str], str] | None:
    """그 단어의 꼴 전부. (바탕, 붙는 것) → 글자."""
    if kind in ADJECTIVE_CLASSES:
        bases, table = _adjective_bases(surface), ADJECTIVE_FORMS
    elif kind in VERB_CLASSES:
        bases, table = _verb_bases(surface, kind), VERB_FORMS
    else:
        return None
    if bases is None:
        return None
    return {(base, after): bases[base] + after for base, afters in table for after in afters}


def keys_of(surface: str, kind: str, form: str) -> list[tuple[str, str]]:
    """form이 그 단어의 어느 꼴인가. 一段의 받는 꼴과 할 수 있는 꼴처럼 둘 이상일 수 있다."""
    found = forms(surface, kind) or {}
    return [key for key, text in found.items() if text == form]


def conjugate(surface: str, kind: str, keys: list[tuple[str, str]]) -> str | None:
    """keys의 꼴로 만든 글자. 꼴이 하나로 정해지지 않으면(書かれる와 書ける) None."""
    found = forms(surface, kind)
    if not found or not keys:
        return None
    made = {found[key] for key in keys}
    return made.pop() if len(made) == 1 else None

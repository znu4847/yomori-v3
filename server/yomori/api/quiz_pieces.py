"""문장 만들기. 단어의 예문을 조각으로 나눠 섞어 내고, 조각을 차례대로 놓게 한다.

조각 나누기는 형태소 분석기(Janome, IPADIC)로 한다. 형태소를 문절에 가깝게 묶는다.
- 자립어(명사, 동사, 형용사, 부사, 연체사, 접속사, 감동사, 접두사)가 조각을 시작한다
- 조사, 조동사, 접미, 비자립인 말, 문장 부호는 앞 조각에 붙는다. 여는 괄호는 뒤 조각에 붙는다
- 이어지는 명사(道路工事), 명사와 바로 뒤의 する(固定した), 동사의 연용형과 그 뒤의 동사(書き始める), 접두사와 그 뒤는 한 조각이다
"""
from __future__ import annotations

from functools import cache
from random import Random
from typing import TYPE_CHECKING

from yomori.api.quiz_sentences import Sentence, split

if TYPE_CHECKING:
    from janome.tokenizer import Token

    from yomori.api.quiz import Entry

FEWEST = 3
MOST = 8
# 붙는 말. 앞 조각에 붙는다.
BOUND = {"助詞", "助動詞"}
BOUND_SUB = {"接尾", "非自立"}
# 명사가 이어져도 한 조각으로 묶지 않는 것. 今日学校で, 彼女毎朝처럼 따로 선 말이다.
LOOSE_NOUN = {"非自立", "副詞可能", "代名詞"}
# 명사 바로 뒤의 する는 한 조각이다(固定した, 克己する).
SURU = {"する", "できる", "される", "させる"}


@cache
def _tokenizer():
    from janome.tokenizer import Tokenizer

    return Tokenizer()


def _starts(previous: Token | None, token: Token) -> bool:
    """이 형태소가 새 조각을 시작하는가."""
    if previous is None:
        return True
    main, sub = token.part_of_speech.split(",")[:2]
    before, before_sub = previous.part_of_speech.split(",")[:2]
    if main == "記号":
        return sub == "括弧開"
    if main == "名詞" and sub in BOUND_SUB and before == "助詞":
        # 조사 뒤의 접미나 비자립 명사(引いて的を의 的)는 앞 말에 붙은 것이 아니다.
        return True
    if main in BOUND or sub in BOUND_SUB:
        return False
    if before == "接頭詞" or (before == "記号" and before_sub == "括弧開"):
        return False
    if main == "名詞" and before == "名詞" and before_sub not in LOOSE_NOUN and sub not in LOOSE_NOUN:
        return False
    if main == "動詞" and token.base_form in SURU and before == "名詞" and before_sub not in LOOSE_NOUN:
        return False
    if main == "動詞" and before == "動詞" and previous.infl_form.startswith("連用"):
        return False
    return True


@cache
def pieces(sentence: str) -> tuple[str, ...]:
    """문장을 조각으로. 조각을 차례대로 이으면 문장이 된다. 문장마다 한 번만 나눈다."""
    chunks: list[str] = []
    previous = None
    for token in _tokenizer().tokenize(sentence):
        if _starts(previous, token):
            chunks.append(token.surface)
        else:
            chunks[-1] += token.surface
        previous = token
    return tuple(chunks)


def usable_pieces(example: Sentence) -> tuple[str, ...] | None:
    """예문 하나의 조각. 셋에서 여덟일 때만 쓴다. 너무 적으면 맞히기 쉽고, 너무 많으면 화면에 다 놓기 어렵다.
    확신하지 못한 예문은 쓰지 않는다. 틀린 일본어를 맞는 답으로 만들 수 있어서다."""
    sentence = example.sentence.strip()
    if example.unsure or not sentence:
        return None
    found = pieces(sentence)
    if not FEWEST <= len(found) <= MOST or len(set(found)) < 2:
        return None
    return found


def usable_examples(entry: Entry) -> list[Sentence]:
    """문장 만들기에 쓸 수 있는 그 단어의 예문들(29부터 단어마다 셋까지)."""
    return [example for example in entry.examples if usable_pieces(example)]


class ArrangeQuiz:
    """문장 만들기. 보기는 맞는 문장 하나이고, 섞은 조각(`pieces`)이 함께 간다. 원래 문장의 차례만 맞다.
    예문이 여럿이면 받을 때마다 쓸 수 있는 것 가운데 하나를 고른다."""

    def __init__(self, candidates: list[Entry]):
        self.askable = [entry for entry in candidates if usable_examples(entry)]

    def options(self, entry: Entry, rng: Random) -> dict:
        example = rng.choice(usable_examples(entry))
        found = usable_pieces(example)
        sentence = "".join(found)
        mixed = list(found)
        # 섞은 것이 원래 문장과 같으면 다시 섞는다. 서로 다른 조각이 둘 이상이라 언젠가 달라진다.
        for _ in range(50):
            rng.shuffle(mixed)
            if "".join(mixed) != sentence:
                break
        where = split(example)
        before, form, after = where if where and "".join(where) == sentence else (sentence, "", "")
        return {
            "answer": sentence, "wrong": [], "pieces": mixed,
            "sentence": {"before": before, "form": form, "after": after, "reading": example.reading, "korean": example.korean},
        }

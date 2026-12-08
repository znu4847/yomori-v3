"""예문에서 문형의 고정 부분이 있는 곳(42). 문법 페이지가 그곳을 표시해 훑어 읽기 쉽게 한다.

`GET /api/grammar/{id}`가 예문을 줄 때마다 셈한다. 저장하지 않는다. 규칙은 `specs/api.md`의 "문법"에 있다.

- 문형을 꼴(괄호 밖의 `・`)로 나누고, 꼴을 빈자리(`〜`)로 나눈 덩어리마다 찾는다. 괄호 안은 있어도 없어도 되고, 괄호 안의
  `・`는 그 가운데 하나다
- 덩어리 안의 글은 40의 검사(`fixed_variants`)처럼 한자 표기(39)로 바꾼 것을 받고, 덩어리의 끝이 활용하는 가나이면
  그것을 뗀 것도 받는다
- 덩어리 전체가 없으면 그 안의 이어진 일부(고정 글이 두 글자 이상)를 찾는다. `〜て（こそ）はじめて`의 앞 て가 で로 활용한 문장이나,
  괄호 뒤가 활용한 `までのことです`를 위해서다
- 덩어리는 문형의 차례대로, 사이에 빈자리 몫으로 한 글자 이상을 두고 놓인 것을 고른다. 놓는 법이 여럿이면 표시하는 글자가
  많은 것, 그래도 여럿이면 뒤에 놓인 것이다. 찾지 못한 덩어리는 건너뛴다(`〜ないことには〜ない`의 정중형 문장은
  ないことには만 표시한다)
- 꼴이 여럿이면 가장 길게 표시되는 꼴이다. 어느 꼴도 없으면 40의 검사가 받은 글을 찾는다. 그래도 없으면 표시가 없다
"""
import re
from collections.abc import Sequence

from yomori.importer.grammar_example import BLANKS, CLOSE, CONJUGATING_ENDS, OPEN, fixed_variants

# 덩어리의 일부만 찾을 때 그 일부의 고정 글이 덮는 글자 수의 아래(이상). 한 글자는 아무 문장에나 있다.
SHORTEST_PART = 2

Part = tuple[str, bool]  # (글, 괄호 안이라 없어도 되는가)


def forms_of(pattern: str) -> list[str]:
    """문형을 괄호 밖의 `・`로 나눈 꼴들."""
    forms, form, depth = [], "", 0
    for char in pattern:
        if char == "・" and depth == 0:
            forms.append(form)
            form = ""
            continue
        if char in OPEN or char in CLOSE:
            depth = max(depth + (1 if char in OPEN else -1), 0)
        form += char
    return forms + [form]


def chunks_of(form: str) -> list[list[Part]]:
    """꼴 하나를 빈자리로 나눈 덩어리들. 덩어리는 (글, 없어도 되는가)의 차례다."""
    found: list[list[Part]] = []
    parts: list[Part] = []
    piece, depth = "", 0
    for char in form + "〜":
        if char in OPEN or char in CLOSE or char in BLANKS:
            if piece:
                parts.append((piece, depth > 0))
            piece = ""
            if char in BLANKS:
                if parts:
                    found.append(parts)
                parts, depth = [], 0
            else:
                depth = max(depth + (1 if char in OPEN else -1), 0)
            continue
        piece += char
    return found


def spellings(text: str, kanji: Sequence[dict[str, str]], ending: bool) -> list[str]:
    """글과 그 한자 표기들. `ending`이면 활용하는 끝 가나를 뗀 것도 든다. 긴 것이 먼저다."""
    values = [text] + [
        text.replace(form["text"], form["spelling"]) for form in kanji if form["text"] and form["spelling"] and form["text"] in text
    ]
    if ending:
        values += [value[:-1] for value in values if len(value) > 2 and value[-1] in CONJUGATING_ENDS]
    return sorted(dict.fromkeys(values), key=len, reverse=True)


def chunk_regexes(parts: list[Part], kanji: Sequence[dict[str, str]]) -> list[re.Pattern[str]]:
    """덩어리를 찾는 식들. 덩어리 전체가 먼저이고, 그다음은 이어진 일부를 고정 글이 많고 긴 것부터다."""
    alternatives = [
        "(?:" + "|".join(
            re.escape(value)
            for choice in (text.split("・") if optional else [text]) if choice
            for value in spellings(choice, kanji, index == len(parts) - 1)
        ) + ")" + ("?" if optional else "")
        for index, (text, optional) in enumerate(parts)
    ]
    spans = sorted(
        ((start, end) for start in range(len(parts)) for end in range(start + 1, len(parts) + 1)),
        key=lambda span: (
            span != (0, len(parts)),
            -sum(not optional for _, optional in parts[span[0]:span[1]]),
            span[0] - span[1],
        ),
    )
    found = []
    for start, end in spans:
        fixed = [text for text, optional in parts[start:end] if not optional]
        if not fixed:
            continue
        if (start, end) != (0, len(parts)) and sum(len(text) for text in fixed) < SHORTEST_PART:
            continue
        found.append(re.compile("".join(alternatives[start:end])))
    return found


def occurrences(regexes: list[re.Pattern[str]], sentence: str) -> list[tuple[int, int]]:
    """덩어리가 놓일 수 있는 자리 모두. 겹치는 것도 든다. 앞의 식(덩어리 전체)이 찾으면 뒤의 식(일부)은 보지 않는다."""
    for regex in regexes:
        found = []
        for start in range(len(sentence)):
            match = regex.match(sentence, start)
            if match and match.end() > start:
                found.append(match.span())
        if found:
            return found
    return []


def better(marks: list[tuple[int, int]], other: list[tuple[int, int]]) -> bool:
    """표시하는 글자가 많은 것, 같으면 뒤에 놓인 것이다."""
    return score(marks) > score(other)


def form_marks(form: str, kanji: Sequence[dict[str, str]], sentence: str) -> list[tuple[int, int]]:
    """꼴 하나의 덩어리들이 있는 곳. 덩어리는 차례대로 놓이고 사이에 한 글자 이상(빈자리 몫)을 둔다."""
    chunks = [occurrences(chunk_regexes(parts, kanji), sentence) for parts in chunks_of(form)]

    def place(index: int, limit: int) -> list[tuple[int, int]]:
        # index번째 덩어리까지를 limit 앞에 놓는 가장 나은 법. 덩어리는 건너뛰어도 된다
        if index < 0:
            return []
        best = place(index - 1, limit)
        for start, end in chunks[index]:
            if end <= limit:
                marks = place(index - 1, start - 1) + [(start, end)]
                if better(marks, best):
                    best = marks
        return best

    return place(len(chunks) - 1, len(sentence))


def find_marks(pattern: str, kanji: Sequence[dict[str, str]], sentence: str) -> list[tuple[int, int]]:
    """문장에서 문형의 고정 부분이 있는 곳. `[시작, 끝)`의 글자(코드 포인트) 위치이고 앞에서부터의 차례다."""
    if not pattern or not sentence:
        return []
    best: list[tuple[int, int]] = []
    for form in forms_of(pattern):
        marks = form_marks(form, kanji, sentence)
        if better(marks, best):
            best = marks
    if best:
        return best
    # 덩어리로 못 찾아도 40의 검사가 받은 글이 있으면 그것을 표시한다.
    for variant in sorted(filter(None, fixed_variants(pattern, kanji)), key=len, reverse=True):
        start = sentence.rfind(variant)
        if start >= 0:
            return [(start, start + len(variant))]
    return []


def score(marks: list[tuple[int, int]]) -> tuple[int, list[tuple[int, int]]]:
    """고르는 값. 표시하는 글자 수, 그다음은 뒤의 자리부터 견준 자리다."""
    return sum(end - start for start, end in marks), sorted(marks, reverse=True)


def utf16(sentence: str, index: int) -> int:
    # 짝 없는 대리 글자가 있어도 실패하지 않는다
    return len(sentence[:index].encode("utf-16-le", "surrogatepass")) // 2


def highlights(pattern: str, kanji: Sequence[dict[str, str]], sentence: str) -> list[list[int]]:
    """API가 주는 꼴. 위치는 UTF-16 단위(자바스크립트 글의 위치)다."""
    return [[utf16(sentence, start), utf16(sentence, end)] for start, end in find_marks(pattern, kanji, sentence)]

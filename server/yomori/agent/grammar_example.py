"""문형의 예문 `grammar_example`과 다시 보기 `check_grammar_example`(40)의 모양 검사와 넣기.

입력과 출력의 모양은 `specs/agent-prompts.md`에 있다. 지시문은 `grammar_example_prompt.py`에 있다.
`kinds.py`가 이 파일을 불러오면 `HANDLERS`에 스스로 등록한다.

틀린 예문은 학습자에게 해롭다. 코드로 볼 수 있는 것은 여기서 본다(조각과 읽기, 문형의 고정 부분, 한국어, 겹침).
어긋난 예문은 그것만 넣지 않는다. 묶음을 통째로 다시 시키지 않는다. 그 자리는 비어 다음 넣기에서 다시 올라간다.
문형을 뜻대로 썼는가, 자연스러운가는 코드로 보지 못한다. 넣은 예문을 다시 보기가 따로 보고 의심되면 "확인 필요"를 붙인다.
"""
import logging
from collections import defaultdict
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from yomori.agent.example import has_hangul, has_kana, is_japanese
from yomori.agent.kinds import HANDLERS, Handler, expect, expect_keys, expect_list, is_ref, is_text
from yomori.agent.relate import storable
from yomori.importer.grammar_detail import is_kanji_char, ruby
from yomori.importer.grammar_example import (
    CHECK_KIND, EXAMPLES_PER_ITEM, KIND, enqueue_example_checks, example_hash, examples_of, fixed_variants, row_hash,
    standing,
)
from yomori.importer.readings import hiragana, is_kana
from yomori.models import GrammarExample, GrammarItem, Task

log = logging.getLogger(__name__)

KEYS = {"ref", "sentence", "pieces", "korean"}
CHECK_KEYS = {"ref", "ok", "reason"}
# 한국어 뜻에 따라 붙은 일본어 문장 부호를 한국어의 것으로 바꾼다. 쉼표 뒤는 띄운다.
KOREAN_MARKS = str.maketrans({"。": ".", "、": ", "})
# 읽기에 올 수 있는 가나 아닌 글자. 장음 기호는 가나다. 문장 부호는 글자 그대로 둔다.
EDGE_MARKS = "「」『』（）()、。，．！？!?・…―〜"
READING_MARKS = frozenset("ー" + EDGE_MARKS)


def is_reading(text: str) -> bool:
    return bool(text) and all(is_kana(char) or char in READING_MARKS for char in text)


def normalize_piece(text: str, reading: str) -> list[list[str]]:
    """조각 하나를 화면이 쓰는 꼴로 다듬는다. 한자가 든 조각은 한자 덩어리마다 읽기를 나눈다. 어긋나면 ValueError다.

    한자가 없는 조각의 읽기는 빈 글로 둔다(가나는 글자 그대로 읽는다). 숫자나 로마자처럼 가나가 아닌 글자에 읽기를
    달았으면 그대로 둔다.
    """
    reading = "".join(reading.split())
    kanji = any(is_kanji_char(char) for char in text)
    # 가나와 문장 부호뿐인 조각은 읽기를 달지 않으므로 답의 읽기를 보지 않는다(は를 わ로 적어도 된다).
    if not kanji and all(is_kana(char) or char in READING_MARKS for char in text):
        return [[text, ""]]
    if reading and not is_reading(reading):
        raise ValueError(f"조각 {text}의 읽기 {reading}에 가나가 아닌 글자가 있다")
    if not kanji:
        return [[text, hiragana(reading)]]
    if not reading:
        raise ValueError(f"한자가 든 조각 {text}에 읽기가 없다")
    # 앞뒤의 문장 부호(「 」 、 。)는 떼어 따로 둔다. 읽기에 같은 부호가 있으면 함께 뗀다.
    head = text[:len(text) - len(text.lstrip(EDGE_MARKS))]
    tail = text[len(text.rstrip(EDGE_MARKS)):]
    if head or tail:
        core = text[len(head):len(text) - len(tail)]
        core_reading = reading.removeprefix(head).removesuffix(tail)
        if core and core_reading and (pieces := ruby(core, core_reading)) is not None:
            return ([[head, ""]] if head else []) + pieces + ([[tail, ""]] if tail else [])
    pieces = ruby(text, reading)
    if pieces is not None:
        return pieces
    # 한자와 가나만으로 된 조각은 가나가 읽기에 그대로 있어야 한다. 숫자 같은 것이 섞였으면 통째로 읽기를 단다.
    if all(is_kanji_char(char) or is_kana(char) for char in text):
        raise ValueError(f"조각 {text}에 읽기 {reading}를 맞춰 달 수 없다")
    return [[text, hiragana(reading)]]


def merge(pieces: list[list[str]]) -> list[list[str]]:
    """읽기가 없는 조각이 이어지면 하나로 붙인다."""
    merged: list[list[str]] = []
    for text, reading in pieces:
        if merged and not reading and not merged[-1][1]:
            merged[-1][0] += text
        else:
            merged.append([text, reading])
    return merged


def judge_example(row: dict[str, Any], answer: dict[str, Any], taken: set[str]) -> tuple[str, list[list[str]], str]:
    """예문 하나를 입력의 줄에 대어 보고 (문장, 조각, 한국어)를 돌려준다. 어긋나면 ValueError다."""
    sentence = answer["sentence"].strip()
    korean = " ".join(answer["korean"].translate(KOREAN_MARKS).split())
    if not sentence or not korean:
        raise ValueError("문장이나 한국어 뜻이 비어 있다")
    if sentence in taken:
        raise ValueError("이미 있는 예문과 같은 문장이다")
    foreign = "".join(char for char in sentence if not is_japanese(char))
    if foreign:
        raise ValueError(f"문장에 일본어가 아닌 글자가 있다: {foreign}")
    if any(char.isspace() for char in sentence):
        raise ValueError("문장에 띄어 쓴 곳이 있다")
    if not has_hangul(korean):
        raise ValueError("한국어 뜻에 한글이 없다")
    if has_kana(korean):
        raise ValueError("한국어 뜻에 가나가 있다")
    pieces: list[list[str]] = []
    for piece in answer["pieces"]:
        if not (isinstance(piece, list) and len(piece) == 2 and all(storable(value) for value in piece)):
            raise ValueError("pieces의 조각은 [글자, 읽기]다")
        text, reading = piece
        if text:
            pieces += normalize_piece(text, reading)
    if "".join(text for text, _ in pieces) != sentence:
        raise ValueError("조각을 이은 것이 문장과 다르다")
    variants = fixed_variants(row["pattern"], row.get("kanji", []))
    if variants and not any(variant in sentence for variant in variants):
        raise ValueError(f"문장에 문형({row['pattern']})이 없다")
    return sentence, merge(pieces), korean


def judge(row: dict[str, Any], answers: list[dict[str, Any]], taken: set[str] = frozenset()) -> tuple[list[tuple[str, list[list[str]], str]], list[str]]:
    """한 문형의 답들을 본다. (넣을 것, 넣지 않은 까닭)이다. 이미 있는 예문(`existing`)이나 앞의 답과 같은 문장은 넣지 않는다."""
    taken = set(taken) | set(row.get("existing", []))
    accepted, reasons = [], []
    for answer in answers:
        try:
            found = judge_example(row, answer, taken)
        except ValueError as exc:
            reasons.append(str(exc))
            continue
        taken.add(found[0])
        accepted.append(found)
    return accepted, reasons


def by_ref(output: Any, key: str = "examples") -> dict[int, list[dict[str, Any]]]:
    grouped: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for answer in (output or {}).get(key, []):
        grouped[answer["ref"]].append(answer)
    return grouped


def rejected(task: Task) -> list[tuple[int, str]]:
    """끝난 작업에서 달라고 한 만큼 받지 못한 문형의 (문형의 id, 까닭). 넣지 않은 예문마다, 모자라게 온 문형마다 한 줄이다."""
    rows = task.input["items"]
    grouped = by_ref(task.output)
    found = []
    for ref, row in enumerate(rows, 1):
        item_id, answers = task.target["grammar_item"][ref - 1], grouped.get(ref, [])
        _, reasons = judge(row, answers)
        found += [(item_id, reason) for reason in reasons]
        if len(answers) < row["count"]:
            found.append((item_id, f"예문 {row['count']}개를 달라 했는데 {len(answers)}개가 왔다"))
    return found


def check(task: Task, output: Any) -> None:
    """답의 모양. ref마다 예문이 그 줄의 `count`개까지다. 모자라게 온 것은 받은 만큼 넣고 다음 넣기에서 다시 묻는다."""
    expect_keys(output, {"examples"}, "출력")
    expect_list(output["examples"], "examples")
    rows = task.input["items"]
    seen: defaultdict[int, int] = defaultdict(int)
    for index, answer in enumerate(output["examples"], 1):
        where = f"examples의 {index}번째"
        expect_keys(answer, KEYS, where)
        expect(is_ref(answer["ref"], len(rows)), f"{where}: ref가 입력에 없다")
        seen[answer["ref"]] += 1
        expect(seen[answer["ref"]] <= rows[answer["ref"] - 1]["count"], f"{where}: ref {answer['ref']}의 예문이 count보다 많다")
        for key in ("sentence", "korean"):
            expect(storable(answer[key]), f"{where}: {key}가 글이 아니다")
        # 조각 하나하나의 모양은 `judge_example`이 본다. 틀린 조각은 그 예문만 넣지 않는다.
        expect_list(answer["pieces"], f"{where}의 pieces")
    expect(len(seen) == len(rows), "examples: 입력의 문형이 모두 있지 않다")


def apply(session: Session, task: Task, output: Any) -> None:
    rows = task.input["items"]
    ids = task.target["grammar_item"]
    items = {item.id: item for item in session.scalars(select(GrammarItem).where(GrammarItem.id.in_(ids)))}
    examples = examples_of(session, ids)
    for ref, answers in sorted(by_ref(output).items()):
        item, row = items.get(ids[ref - 1]), rows[ref - 1]
        # 받아 간 사이에 지워졌거나 문형이나 뜻이 바뀐 문형에는 옛 값으로 쓴 예문을 넣지 않는다.
        if item is None or row_hash(row) != example_hash(item):
            continue
        current, stale = standing(examples.get(item.id, []), example_hash(item))
        # 낡은 예문(쓴 뒤에 문형이나 뜻이 달라진 것)은 화면에 보이지 않는다. 새 예문이 오면 지운다.
        for example in stale:
            session.delete(example)
        need = EXAMPLES_PER_ITEM - len(current)
        accepted, reasons = judge(row, answers, {example.sentence for example in current})
        for reason in reasons:
            log.info("예문을 넣지 않았다. 작업 %s, %s: %s", task.id, row["pattern"], reason)
        for sentence, pieces, korean in accepted[:max(need, 0)]:
            session.add(GrammarExample(
                item_id=item.id, sentence=sentence, pieces=pieces, korean=korean, written_by="에이전트",
                source_hash=example_hash(item),
            ))
    session.flush()
    enqueue_example_checks(session, run_id=task.run_id)


# check_grammar_example

def check_check(task: Task, output: Any) -> None:
    expect_keys(output, {"examples"}, "출력")
    expect_list(output["examples"], "examples")
    rows = task.input["examples"]
    seen = set()
    for index, answer in enumerate(output["examples"], 1):
        where = f"examples의 {index}번째"
        expect_keys(answer, CHECK_KEYS, where)
        expect(is_ref(answer["ref"], len(rows)), f"{where}: ref가 입력에 없다")
        expect(answer["ref"] not in seen, f"{where}: ref {answer['ref']}이 두 번 나온다")
        seen.add(answer["ref"])
        expect(isinstance(answer["ok"], bool), f"{where}: ok가 참거짓이 아니다")
        expect(is_text(answer["reason"]), f"{where}: reason이 글이 아니다")
        expect(answer["ok"] or answer["reason"].strip() != "", f"{where}: 의심한 예문의 reason이 비어 있다")
    expect(len(seen) == len(rows), "examples: 입력의 예문이 모두 있지 않다")


def apply_check(session: Session, task: Task, output: Any) -> None:
    rows = task.input["examples"]
    ids = task.target["grammar_example"]
    examples = {example.id: example for example in session.scalars(select(GrammarExample).where(GrammarExample.id.in_(ids)))}
    for answer in output["examples"]:
        example, row = examples.get(ids[answer["ref"] - 1]), rows[answer["ref"] - 1]
        # 받아 간 사이에 지웠거나 고친 예문은 건드리지 않는다.
        if example is None or example.edited or example.sentence != row["sentence"]:
            continue
        example.checked = True
        if not answer["ok"]:
            example.unsure, example.unsure_reason = True, answer["reason"].strip()


HANDLERS[KIND] = Handler(check, apply)
HANDLERS[CHECK_KIND] = Handler(check_check, apply_check)

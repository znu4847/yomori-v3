"""작업의 종류마다 출력의 모양을 검사하고 결과를 데이터베이스에 넣는다.

입력과 출력의 모양은 `specs/agent-prompts.md`에 있다. 종류를 더할 때는 `HANDLERS`에 더한다.
검사(`check`)는 아무것도 고치지 않는다. 틀리면 `OutputError`를 낸다. 넣기(`apply`)는 검사를 통과한 것만 받는다.
"""
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from yomori.agent.intake_kinds import apply_verify_word, apply_write_gloss, check_verify_word, check_write_gloss
from yomori.agent.memo import apply_memo, check_memo
from yomori import review
from yomori.importer.tasks import prepare_check_words
from yomori.importer.kanji_readings import queue_after_meaning
from yomori.models import Kanji, Task, Word, WordGloss, WordKanji, make_gloss_key

READING_TYPES = ("음독", "훈독", "특")
FIELDS = {"reading": "읽기", "gloss": "뜻", "surface": "표기", "pattern": "붙는 꼴", "example": "예문"}
# 표현에만 있는 칸. 입력의 줄에 `pattern`과 `examples`가 있는 단어만 이 칸으로 올릴 수 있다.
EXPRESSION_FIELDS = ("pattern", "example")


class OutputError(ValueError):
    pass


def expect(condition: bool, message: str) -> None:
    if not condition:
        raise OutputError(message)


def expect_keys(value: Any, keys: set[str], where: str) -> None:
    expect(isinstance(value, dict), f"{where}: 객체가 아니다")
    expect(set(value) == keys, f"{where}: 키가 {sorted(keys)}이어야 한다. 받은 것은 {sorted(value)}")


def expect_list(value: Any, where: str) -> None:
    expect(isinstance(value, list), f"{where}: 배열이 아니다")


def is_text(value: Any) -> bool:
    return isinstance(value, str)


def is_ref(value: Any, count: int) -> bool:
    return type(value) is int and 1 <= value <= count


def flag(item: Word | Kanji, note: str) -> None:
    """확인 필요를 켜고 이유를 후보로 올린다. 내가 고친 줄(`edited`)은 건드리지 않는다."""
    review.flag(item, note)


def target_words(session: Session, task: Task) -> list[Word | None]:
    ids = (task.target or {}).get("word", [])
    found = {word.id: word for word in session.scalars(select(Word).where(Word.id.in_(ids)))} if ids else {}
    return [found.get(word_id) for word_id in ids]


# check_words

def check_check_words(task: Task, output: Any) -> None:
    expect_keys(output, {"suspects"}, "출력")
    expect_list(output["suspects"], "suspects")
    count = len(task.input["words"])
    for index, suspect in enumerate(output["suspects"], 1):
        where = f"suspects의 {index}번째"
        expect(isinstance(suspect, dict), f"{where}: 객체가 아니다")
        example = suspect.get("field") == "example"
        expect_keys(suspect, {"ref", "field", "reason", "suggestion", *(["example"] if example else [])}, where)
        expect(is_ref(suspect["ref"], count), f"{where}: ref가 입력에 없다")
        expect(is_text(suspect["field"]) and suspect["field"] in FIELDS, f"{where}: field는 {', '.join(FIELDS)} 가운데 하나다")
        row = task.input["words"][suspect["ref"] - 1]
        if suspect["field"] in EXPRESSION_FIELDS:
            expect("examples" in row, f"{where}: {suspect['field']}는 표현에만 쓴다")
        if example:
            expect(is_ref(suspect["example"], len(row["examples"])), f"{where}: example이 그 단어의 예문에 없다")
        expect(is_text(suspect["reason"]) and suspect["reason"].strip() != "", f"{where}: reason이 비어 있다")
        expect(is_text(suspect["suggestion"]), f"{where}: suggestion이 글이 아니다")


def apply_check_words(session: Session, task: Task, output: Any) -> None:
    words = target_words(session, task)
    for suspect in output["suspects"]:
        word = words[suspect["ref"] - 1]
        if word is None:
            continue
        field, reason, suggestion = FIELDS[suspect["field"]], suspect["reason"].strip(), suspect["suggestion"].strip()
        current = None
        label = field
        if suspect["field"] == "example":
            # 어느 예문인지는 그때의 값(예문 한 줄)으로 적는다. 받아 간 사이에 그 예문이 바뀌었으면 올리지 않는다.
            current = task.input["words"][suspect["ref"] - 1]["examples"][suspect["example"] - 1]
            if current not in review.example_values(session, word):
                continue
            label = f"예문({current.split(' / ')[0]})"
        note = f"{label}: {reason}" + (f" (제안: {suggestion})" if suggestion else "")
        review.suspect(
            session, word, field, reason, found_by="에이전트", suggestion=suggestion, note=note, current=current,
        )


# reading_type

def check_reading_type(task: Task, output: Any) -> None:
    expect_keys(output, {"words"}, "출력")
    expect_list(output["words"], "words")
    rows = task.input["words"]
    seen = set()
    for index, answer in enumerate(output["words"], 1):
        where = f"words의 {index}번째"
        expect_keys(answer, {"ref", "types", "unsure"}, where)
        expect(is_ref(answer["ref"], len(rows)), f"{where}: ref가 입력에 없다")
        expect(answer["ref"] not in seen, f"{where}: ref {answer['ref']}이 두 번 나온다")
        seen.add(answer["ref"])
        expect(isinstance(answer["unsure"], bool), f"{where}: unsure가 참거짓이 아니다")
        expect_list(answer["types"], f"{where}의 types")
        wanted = [letter["char"] for letter in rows[answer["ref"] - 1]["kanji"]]
        for letter in answer["types"]:
            expect_keys(letter, {"char", "type"}, f"{where}의 types")
            expect(letter["type"] in READING_TYPES, f"{where}: type은 {', '.join(READING_TYPES)} 가운데 하나다")
        got = [letter["char"] for letter in answer["types"]]
        expect(got == wanted, f"{where}: 한자가 입력의 순서와 다르다. 입력은 {''.join(wanted)}")
    expect(len(seen) == len(rows), "words: 입력의 단어가 모두 있지 않다")


def apply_reading_type(session: Session, task: Task, output: Any) -> None:
    words = target_words(session, task)
    for answer in output["words"]:
        word = words[answer["ref"] - 1]
        if word is None:
            continue
        links = list(session.scalars(
            select(WordKanji).where(WordKanji.word_id == word.id).order_by(WordKanji.position)
        ))
        # 받아 간 사이에 내가 읽기나 표기를 고친 단어다. 옛 값으로 가른 답을 넣지 않는다.
        if len(links) != len(answer["types"]) or review.fixed_after(session, word, ("읽기", "표기"), task.created_at):
            continue
        for link, letter in zip(links, answer["types"]):
            # 카드의 섹션이나 코드가 이미 정한 것, 내가 고친 것은 덮지 않는다.
            if link.reading_type == "모름" and not link.edited:
                link.reading_type = letter["type"]
        if answer["unsure"]:
            flag(word, review.READING_TYPE_UNSURE)


# merge_glosses

def check_merge_glosses(task: Task, output: Any) -> None:
    expect_keys(output, {"result", "glosses", "note"}, "출력")
    expect(output["result"] in ("merged", "conflict"), "result는 merged, conflict 가운데 하나다")
    expect_list(output["glosses"], "glosses")
    expect(is_text(output["note"]), "note가 글이 아니다")
    glosses = output["glosses"]
    expect(all(is_text(gloss) and gloss.strip() != "" for gloss in glosses), "glosses에 빈 뜻이 있다")
    if output["result"] == "conflict":
        expect(glosses == [], "conflict이면 glosses는 빈 배열이다")
        expect(output["note"].strip() != "", "conflict이면 note에 무엇이 맞지 않는지 적는다")
        return
    expect(glosses != [], "merged이면 glosses가 비어 있을 수 없다")
    keys = [make_gloss_key(gloss) for gloss in glosses]
    expect(len(set(keys)) == len(keys), "glosses에 같은 뜻이 두 번 있다")
    written = {make_gloss_key(gloss) for source in task.input["sources"] for gloss in source["glosses"]}
    made = [gloss for gloss, key in zip(glosses, keys) if key not in written]
    expect(not made, f"학습자가 적지 않은 표현이 있다: {', '.join(made)}")


def apply_merge_glosses(session: Session, task: Task, output: Any) -> None:
    word, = target_words(session, task) or [None]
    # 받아 간 사이에 내가 뜻을 고친 단어에는 옛 뜻으로 맞춘 답을 넣지 않는다.
    if word is None or review.fixed_after(session, word, ("뜻",), task.created_at):
        return
    if output["result"] == "conflict":
        # 뜻을 고치면 풀리는 의심이다. 고친 뜻은 그 단어가 적힌 모든 줄에 들어간다.
        review.suspect(session, word, "뜻", review.CONFLICT + output["note"].strip(), found_by="에이전트")
        return
    existing = list(session.scalars(
        select(WordGloss).where(WordGloss.word_id == word.id).order_by(WordGloss.position, WordGloss.id)
    ))
    by_key = {line.gloss_key: line for line in existing}
    written = {make_gloss_key(gloss) for source in task.input["sources"] for gloss in source["glosses"]}
    kept = [by_key[key] for gloss in output["glosses"] if (key := make_gloss_key(gloss)) in by_key]
    # 작업을 올린 뒤에 노트가 바뀌어 뜻을 다시 넣은 단어다. 옛 카드의 뜻으로 맞춘 답을 넣지 않는다.
    if not kept or any(not line.edited and line.gloss_key not in written for line in existing):
        return
    # 맞추기는 줄이고 순서를 바꿀 뿐이다. 줄을 새로 만들지 않는다.
    # 내가 고친 뜻은 목록에 없어도 지우지 않고 뒤에 둔다.
    ordered = kept + [line for line in existing if line.edited and line not in kept]
    for line in existing:
        if line not in ordered:
            session.delete(line)
    for position, line in enumerate(ordered, 1):
        if line.position != position:
            line.position = position


# kanji_meaning

def check_kanji_meaning(task: Task, output: Any) -> None:
    expect_keys(output, {"meanings"}, "출력")
    expect_list(output["meanings"], "meanings")
    for index, answer in enumerate(output["meanings"], 1):
        where = f"meanings의 {index}번째"
        expect_keys(answer, {"char", "meaning", "unsure"}, where)
        expect(is_text(answer["meaning"]) and answer["meaning"].strip() != "", f"{where}: meaning이 비어 있다")
        expect(isinstance(answer["unsure"], bool), f"{where}: unsure가 참거짓이 아니다")
    wanted = [row["char"] for row in task.input["kanji"]]
    got = [answer["char"] for answer in output["meanings"]]
    expect(got == wanted, f"meanings: 한자가 입력의 순서와 다르다. 입력은 {''.join(wanted)}")


def apply_kanji_meaning(session: Session, task: Task, output: Any) -> None:
    chars = [answer["char"] for answer in output["meanings"]]
    found = {row.char: row for row in session.scalars(select(Kanji).where(Kanji.char.in_(chars)))}
    filled: list[str] = []
    for answer in output["meanings"]:
        kanji = found.get(answer["char"])
        # 그 사이에 카드가 들어와 등록이 된 한자와 내가 고친 한자에는 넣지 않는다.
        if kanji is None or kanji.status != "임시":
            continue
        # 내가 뜻을 고친 임시 한자도 음훈은 채운다.
        filled.append(kanji.char)
        if kanji.edited:
            continue
        kanji.meaning = " ".join(answer["meaning"].split())
        if answer["unsure"]:
            review.suspect(session, kanji, "뜻", review.MEANING_UNSURE, found_by="에이전트")
    # 뜻이 생긴 임시 한자에 이어서 음훈을 올린다. 설정이 꺼져 있으면 올리지 않는다(35).
    queue_after_meaning(session, filled, task.origin, task.run_id)


# 자기 파일에 둔 종류. 위의 도우미를 쓰므로 여기서 가져온다.
from yomori.agent.relate import apply_relate, check_relate  # noqa: E402


@dataclass(frozen=True)
class Handler:
    check: Callable[[Task, Any], None]
    apply: Callable[[Session, Task, Any], None]
    # 큐가 작업을 내주기 직전에 부른다. 올린 뒤에 달라지는 것을 입력에 싣는 종류만 둔다.
    prepare: Callable[[Session, Task], None] | None = None
    # 작업이 실패로 굳을 때 부른다. 답을 받지 못한 것을 다음에 다시 올리게 표시를 되돌리는 종류만 둔다.
    failed: Callable[[Session, Task], None] | None = None


HANDLERS: dict[str, Handler] = {
    "check_words": Handler(check_check_words, apply_check_words, prepare_check_words),
    "reading_type": Handler(check_reading_type, apply_reading_type),
    "merge_glosses": Handler(check_merge_glosses, apply_merge_glosses),
    "kanji_meaning": Handler(check_kanji_meaning, apply_kanji_meaning),
    "write_gloss": Handler(check_write_gloss, apply_write_gloss),
    "verify_word": Handler(check_verify_word, apply_verify_word),
    "memo": Handler(check_memo, apply_memo),
    "relate": Handler(check_relate, apply_relate),
}

# 자기 파일에 있는 종류. 불러오면 HANDLERS에 스스로 등록한다. 위의 것을 쓰므로 맨 아래에서 불러온다.
from yomori.agent import (  # noqa: E402, F401
    card_agent, categorize, example, grammar, grammar_detail, grammar_example, kanji_readings, recheck, recommend,
)

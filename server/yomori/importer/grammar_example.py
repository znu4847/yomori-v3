"""문형의 예문 `grammar_example`과 다시 보기 `check_grammar_example`(40). 올리기와 보고.

    python -m yomori.importer.grammar_example [--rejected]

    python -m yomori.importer.grammar_example --enqueue --limit 10

지금 넣으면 예문을 쓸 문형의 수, 작업의 수와 어림 토큰을 보여 준다. `--rejected`는 끝난 작업의 답 가운데 검사에 어긋나
넣지 않은 예문과 그 까닭을 보여 준다. `--enqueue --limit N`은 예문을 쓸 문형 가운데 노트 전체에 고르게 흩어진 N개만
작업으로 올린다(표본). 이것만 데이터베이스를 고친다.

규칙은 `specs/workflow.md`의 "문법 노트"에, 지시문과 답의 모양은 `specs/agent-prompts.md`에 있다.
예문은 노트의 오류를 다 고친 뒤에 쓴다. 고쳐지기 전의 문형이나 뜻으로 쓰지 않기 위해서다.
"""
import argparse
from collections import Counter
from collections.abc import Sequence
from itertools import batched
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from yomori.importer.example import SHAPE_FAILURE
from yomori.importer.grammar import CHECK_KIND as CHECK_GRAMMAR_KIND, item_hash
from yomori.importer.grammar_detail import pattern_hash
from yomori.importer.report import ImportReport
from yomori.importer.tasks import ACTIVE_STATUSES
from yomori.models import Fix, GrammarExample, GrammarItem, GrammarNote, Task
from yomori.notefix import WAITING as NOTE_WAITING

KIND = "grammar_example"
CHECK_KIND = "check_grammar_example"
# 문형마다 두는 예문의 수
EXAMPLES_PER_ITEM = 2
# 한 작업에 묶는 문형의 수(예문은 그 두 배). 40의 표본에서 10문형이 22초, 7,431토큰이었다. 토큰은 작업마다
# 늘 실리는 몫이 대부분이지만, 한 답에서 예문 하나가 틀리면 그것만 다시 묻게 되므로 더 크게 묶지 않았다.
# 결과는 changes/archive/40-grammar-examples에 있다.
GRAMMAR_EXAMPLE_BATCH = 10
# 다시 보기 한 작업에 묶는 예문의 수
CHECK_EXAMPLE_BATCH = 20
# 같은 값(문형, 뜻)으로 예문을 묻는 횟수의 위. 다시 보기도 같은 예문을 이만큼까지 묻는다.
MAX_ASKS = 3
# 어림 토큰. 40의 표본에서 잰 값에 맞춘 것이다(작업마다 늘 실리는 것, 문형마다). 쓰기는 10문형 7,431,
# 3문형 6,876이었고 다시 보기는 예문 15개 6,150, 5개 4,289였다.
TOKENS_PER_TASK = 6000
TOKENS_PER_ITEM = 150
TOKENS_PER_CHECK_TASK = 3400
TOKENS_PER_CHECK = 190
# 활용하는 끝. 고정 부분의 끝이 이것이면 떼고도 받는다(`fixed_variants`).
CONJUGATING_ENDS = frozenset("うくぐすずつづぬふぶぷむゆるいだ")
# 문형을 나누는 글자. 빈자리, 꼴의 가름, 괄호다.
BLANKS = "〜~～∼"
OPEN, CLOSE = "（(", "）)"


def example_hash(item: GrammarItem) -> str:
    """예문이 기대는 문형과 뜻의 지문. 달라지면 다시 쓴다."""
    return item_hash(item.pattern, item.meaning)


def row_hash(row: dict[str, Any]) -> str:
    return item_hash(row["pattern"], row["meaning"])


def kept(example: GrammarExample) -> bool:
    """에이전트가 덮지 않는 예문. 내가 쓰거나 고친 것이다. 문형이 바뀌어도 그대로 두고 수에 든다."""
    return example.edited or example.written_by == "나"


def standing(examples: Sequence[GrammarExample], source_hash: str) -> tuple[list[GrammarExample], list[GrammarExample]]:
    """문형의 예문을 (수에 드는 것, 낡은 것)으로 가른다. 낡은 것은 그 뒤에 문형이나 뜻이 달라진 에이전트의 예문이다."""
    current = [example for example in examples if kept(example) or example.source_hash == source_hash]
    return current, [example for example in examples if example not in current]


def examples_of(session: Session, item_ids: Sequence[int] | None = None) -> dict[int, list[GrammarExample]]:
    query = select(GrammarExample).order_by(GrammarExample.id)
    if item_ids is not None:
        query = query.where(GrammarExample.item_id.in_(item_ids))
    found: dict[int, list[GrammarExample]] = {}
    for example in session.scalars(query):
        found.setdefault(example.item_id, []).append(example)
    return found


def fixed_parts(pattern: str) -> list[list[str]]:
    """문형의 꼴(`・`로 나눈 것)마다 고정 부분의 후보. 빈자리와 괄호로 나눈 조각 가운데 가장 긴 것이다.

    괄호 안은 빼도 되는 글이라 후보로 삼지 않는다. 괄호 밖에 글이 없으면 괄호 안의 것을 쓴다.
    길이가 같은 조각이 여럿이면 모두 후보다(`ただ〜のみ`의 ただ와 のみ). 문장에는 그 가운데 하나가 있으면 된다.
    """
    found = []
    for form in pattern.split("・"):
        outside: list[str] = []
        inside: list[str] = []
        piece, depth = "", 0
        for char in form + "〜":
            if char in OPEN or char in CLOSE or char in BLANKS:
                (inside if depth else outside).append(piece)
                piece = ""
                depth += 1 if char in OPEN else -1 if char in CLOSE else 0
                depth = max(depth, 0)
                continue
            piece += char
        pieces = [text for text in outside if text] or [text for text in inside if text]
        if pieces:
            longest = max(len(text) for text in pieces)
            found.append(list(dict.fromkeys(text for text in pieces if len(text) == longest)))
    return found


def fixed_variants(pattern: str, kanji: Sequence[dict[str, str]]) -> list[str]:
    """문장에 있으면 되는 글. 고정 부분, 그 안의 히라가나를 한자 표기(39)로 바꾼 것, 그 둘의 끝 가나 하나를 뗀 것이다.

    끝을 떼는 것은 활용한 꼴을 받기 위해서다(`かねる` → `かね`, `べきだ` → `べき`). 활용하는 끝(う단, い, だ)이고
    두 글자 넘게 남을 때만 뗀다. `とは`를 `と`로 떼면 아무 문장이나 받게 된다.
    """
    variants: list[str] = []
    for candidates in fixed_parts(pattern):
        for text in candidates:
            spelled = [text] + [
                text.replace(form["text"], form["spelling"]) for form in kanji if form["text"] and form["text"] in text
            ]
            for value in spelled:
                variants.append(value)
                if len(value) > 2 and value[-1] in CONJUGATING_ENDS:
                    variants.append(value[:-1])
    return list(dict.fromkeys(variants))


def kanji_of(item: GrammarItem) -> list[dict[str, str]]:
    """지금 문형으로 받은 한자 표기(39)의 (히라가나, 표기)."""
    if item.detail_hash != pattern_hash(item.pattern):
        return []
    return [{"text": form["text"], "spelling": form["spelling"]} for form in item.kanji_forms or []]


def item_row(item: GrammarItem, examples: Sequence[GrammarExample]) -> dict[str, Any]:
    """입력의 줄 하나. `count`는 써 줄 예문의 수, `existing`은 이미 있어 수에 드는 예문의 문장이다."""
    current, _ = standing(examples, example_hash(item))
    return {
        "pattern": item.pattern, "meaning": item.meaning, "kanji": kanji_of(item),
        "count": EXAMPLES_PER_ITEM - len(current), "existing": [example.sentence for example in current],
    }


def number_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{"ref": ref, **row} for ref, row in enumerate(rows, 1)]


def held_notes(session: Session, skip_task: int | None = None) -> set[int]:
    """예문을 아직 쓰지 않는 노트. 검사 작업이 남았거나, 열린 후보(대기)나 승인했지만 노트에 적용하지 않은 고침
    (대기, 적용 못 함. 동기화가 다시 해 본다)이 있다.

    `skip_task`는 지금 답을 넣고 있는(아직 "진행 중"인) 검사 작업이다.
    """
    held = {
        note_id
        for task in session.scalars(select(Task).where(
            Task.kind == CHECK_GRAMMAR_KIND, Task.status.in_(ACTIVE_STATUSES), Task.id != (skip_task or 0),
        ))
        for note_id in (task.target or {}).get("grammar_note", [])
    }
    rows = session.execute(
        select(Fix.grammar_note_id, GrammarItem.note_id)
        .outerjoin(GrammarItem, GrammarItem.id == Fix.grammar_item_id)
        .where(
            or_(Fix.grammar_note_id.is_not(None), Fix.grammar_item_id.is_not(None)),
            or_(Fix.status == "대기", (Fix.status == "고침") & Fix.note_status.in_(NOTE_WAITING)),
        )
    )
    held.update(note_id or item_note_id for note_id, item_note_id in rows)
    return held


def times_asked(task: Task, item_ids: set[int]) -> dict[int, int]:
    """끝났거나 실패한 `grammar_example` 작업이 그 문형에 몇 번 물은 것으로 칠 것인가.

    끝난 작업은 달라고 한 만큼 받지 못한 문형(넣지 않은 예문이 있거나 모자라게 온 것)만 한 번으로 센다.
    답의 모양이 틀려 굳은 작업은 다 물은 것으로, Hermes가 안 된 것으로 굳은 것은 한 번으로 센다.
    """
    ids = (task.target or {}).get("grammar_item", [])
    if task.status != "끝남":
        times = MAX_ASKS if (task.reason or "").startswith(SHAPE_FAILURE) else 1
        return {item_id: times for item_id in ids if item_id in item_ids}
    # 검사는 `agent/grammar_example.py`에 있고 그 파일이 이 파일을 가져다 쓴다. 그래서 여기서 불러온다.
    from yomori.agent.grammar_example import rejected

    return {item_id: 1 for item_id, _ in rejected(task) if item_id in item_ids}


def waiting_items(
    session: Session, skip_task: int | None = None,
) -> list[tuple[GrammarNote, list[tuple[int, dict[str, Any]]]]]:
    """예문을 쓸 문형. 노트마다 (노트, [(문형의 id, 입력의 줄)])이다.

    검사를 마쳤고(내가 고친 문형은 검사하지 않는다), 지금 문형으로 한자 표기(39)를 받았고, 수에 드는 예문이 둘보다
    적은 문형이다. 예문을 쓰지 않는 노트(`held_notes`), 대기 중이거나 받아 간 작업에 든 문형, 지금 값으로 이미
    `MAX_ASKS`번 물어 받지 못한 문형은 올리지 않는다.
    """
    held = held_notes(session, skip_task)
    candidates: list[tuple[GrammarNote, list[tuple[int, dict[str, Any]]]]] = []
    examples = examples_of(session)
    flat: dict[int, dict[str, Any]] = {}
    for note in session.scalars(select(GrammarNote).order_by(GrammarNote.id)):
        if note.id in held:
            continue
        session.refresh(note)
        rows = []
        for item in note.items:
            checked = item.edited or item.checked_hash == item_hash(item.pattern, item.meaning)
            if not checked or item.detail_hash != pattern_hash(item.pattern):
                continue
            row = item_row(item, examples.get(item.id, []))
            if row["count"] > 0:
                rows.append((item.id, row))
                flat[item.id] = row
        if rows:
            candidates.append((note, rows))

    busy: set[int] = set()
    asked: Counter[tuple[int, str]] = Counter()
    for task in session.scalars(select(Task).where(Task.kind == KIND)):
        ids = (task.target or {}).get("grammar_item", [])
        if flat.keys().isdisjoint(ids):
            continue
        if task.status in ACTIVE_STATUSES:
            busy.update(ids)
            continue
        rows = dict(zip(ids, task.input["items"]))
        for item_id, times in times_asked(task, set(flat)).items():
            asked[item_id, row_hash(rows[item_id])] += times
    return [
        (note, kept_rows) for note, rows in candidates
        if (kept_rows := [
            (item_id, row) for item_id, row in rows
            if item_id not in busy and asked[item_id, row_hash(row)] < MAX_ASKS
        ])
    ]


def spread(rows: list[tuple[int, dict[str, Any]]], limit: int) -> list[tuple[int, dict[str, Any]]]:
    """`limit`개를 고르게 고른다. 노트의 앞에서만 고르면 테마 몇 개만 보게 된다."""
    if limit >= len(rows):
        return rows
    return [rows[index * len(rows) // limit] for index in range(limit)]


def enqueue_grammar_examples(
    session: Session, *, run_id: int | None = None, report: ImportReport | None = None, limit: int | None = None,
    skip_task: int | None = None,
) -> int:
    """예문을 쓸 문형에 `grammar_example` 작업을 올린다. 올린 작업의 수다.

    넣기가 부르고, 검사(`check_grammar`)가 끝날 때와 한자 표기(`grammar_detail`)의 답을 넣을 때도 부른다.
    검사가 끝날 때는 그 작업(`skip_task`)이 아직 "진행 중"이라 빼고 본다. `limit`을 주면 노트마다 그만큼만 고르게
    골라 올린다(표본).
    """
    if report is not None:
        report.tasks.setdefault(KIND, 0)
    session.flush()
    count = 0
    for note, rows in waiting_items(session, skip_task):
        if limit is not None:
            rows = spread(rows, limit)
        for chunk in batched(rows, GRAMMAR_EXAMPLE_BATCH):
            session.add(Task(
                kind=KIND, status="대기", origin="넣기", run_id=run_id,
                input={"note": note.title, "items": number_rows([row for _, row in chunk])},
                target={"grammar_note": [note.id], "grammar_item": [item_id for item_id, _ in chunk]},
            ))
            count += 1
    if report is not None:
        report.tasks[KIND] += count
    session.flush()
    return count


def reading_of(pieces: list[list[str]]) -> str:
    """조각의 읽기를 이은 문장 전체의 읽기. 한자가 없는 조각은 글자 그대로다."""
    return "".join(reading or text for text, reading in pieces)


def check_rows(session: Session) -> list[tuple[GrammarNote, list[tuple[int, dict[str, Any]]]]]:
    """다시 볼 예문. 에이전트가 쓰고 아직 다시 보지 않은 지금의 예문이다. 노트마다 (노트, [(예문의 id, 입력의 줄)])이다.

    대기 중이거나 받아 간 다시 보기 작업에 든 예문, 다시 보기가 `MAX_ASKS`번 실패한 예문은 올리지 않는다.
    """
    busy: set[int] = set()
    failed: Counter[int] = Counter()
    for task in session.scalars(select(Task).where(Task.kind == CHECK_KIND, Task.status != "끝남")):
        ids = (task.target or {}).get("grammar_example", [])
        if task.status in ACTIVE_STATUSES:
            busy.update(ids)
        else:
            failed.update(ids)
    found: dict[int, tuple[GrammarNote, list[tuple[int, dict[str, Any]]]]] = {}
    query = (
        select(GrammarExample, GrammarItem).join(GrammarItem, GrammarItem.id == GrammarExample.item_id)
        .where(GrammarExample.checked.is_(False), GrammarExample.written_by == "에이전트", GrammarExample.edited.is_(False))
        .order_by(GrammarItem.note_id, GrammarItem.position, GrammarExample.id)
    )
    for example, item in session.execute(query):
        if example.id in busy or failed[example.id] >= MAX_ASKS or example.source_hash != example_hash(item):
            continue
        row = {
            "pattern": item.pattern, "meaning": item.meaning, "sentence": example.sentence,
            "reading": reading_of(example.pieces), "korean": example.korean,
        }
        found.setdefault(item.note_id, (item.note, []))[1].append((example.id, row))
    return list(found.values())


def enqueue_example_checks(session: Session, *, run_id: int | None = None, report: ImportReport | None = None) -> int:
    """다시 볼 예문에 `check_grammar_example` 작업을 올린다. 넣기와 예문을 넣을 때 부른다. 올린 작업의 수다."""
    if report is not None:
        report.tasks.setdefault(CHECK_KIND, 0)
    session.flush()
    count = 0
    for note, rows in check_rows(session):
        for chunk in batched(rows, CHECK_EXAMPLE_BATCH):
            session.add(Task(
                kind=CHECK_KIND, status="대기", origin="넣기", run_id=run_id,
                input={"note": note.title, "examples": number_rows([row for _, row in chunk])},
                target={"grammar_note": [note.id], "grammar_example": [example_id for example_id, _ in chunk]},
            ))
            count += 1
    if report is not None:
        report.tasks[CHECK_KIND] += count
    session.flush()
    return count


def estimate_tokens(tasks: int, items: int) -> int:
    checks = -(-items * EXAMPLES_PER_ITEM // CHECK_EXAMPLE_BATCH)
    return (
        TOKENS_PER_TASK * tasks + TOKENS_PER_ITEM * items
        + TOKENS_PER_CHECK_TASK * checks + TOKENS_PER_CHECK * items * EXAMPLES_PER_ITEM
    )


def main() -> None:
    from yomori.db import make_engine

    parser = argparse.ArgumentParser(description="grammar_example 작업의 수와 어림 토큰을 잰다")
    parser.add_argument("--rejected", action="store_true", help="끝난 작업의 답 가운데 넣지 않은 예문과 그 까닭")
    parser.add_argument("--enqueue", action="store_true", help="작업을 올린다(데이터베이스를 고친다)")
    parser.add_argument("--limit", type=int, help="--enqueue와 함께. 노트마다 고르게 흩어진 이만큼의 문형만 올린다")
    args = parser.parse_args()
    engine = make_engine()
    try:
        with Session(engine) as session:
            waiting = waiting_items(session)
            items = sum(len(rows) for _, rows in waiting)
            tasks = sum(-(-len(rows) // GRAMMAR_EXAMPLE_BATCH) for _, rows in waiting)
            print(f"예문을 쓸 문형 {items}개, 작업 {tasks}개(묶음 {GRAMMAR_EXAMPLE_BATCH}), 다시 보기를 더한 어림 {estimate_tokens(tasks, items):,} 토큰")
            if args.rejected:
                from yomori.agent.grammar_example import rejected

                for task in session.scalars(select(Task).where(Task.kind == KIND, Task.status == "끝남").order_by(Task.id)):
                    for item_id, reason in rejected(task):
                        item = session.get(GrammarItem, item_id)
                        print(f"작업 {task.id}, {item or item_id}: {reason}")
            if args.enqueue:
                count = enqueue_grammar_examples(session, limit=args.limit)
                session.commit()
                print(f"작업 {count}개를 올렸다")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()

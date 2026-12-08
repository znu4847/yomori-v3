"""`example` 작업의 입력을 만들고 올리는 곳. 규칙은 `specs/workflow.md`의 "8. 예문 쓰기"에 있다.

    python -m yomori.importer.example [--batch 30]

    python -m yomori.importer.example --rejected

지금의 단어장에 넣기를 돌리면 올라갈 `example` 작업의 수, 쓸 예문의 수와 어림 토큰을 보여 준다. 아무것도 고치지 않는다.
`--rejected`는 끝난 작업의 답 가운데 검사에 어긋나 넣지 않은 예문과 그 까닭을 보여 준다.

예문은 "처리 중"과 따로다. 여기서 올리는 작업은 단어의 `agent_done`을 끄지 않는다.
"""
import argparse
import hashlib
import json
from collections import Counter, defaultdict
from collections.abc import Sequence
from datetime import datetime
from itertools import batched
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from yomori.importer.expressions import is_expression
from yomori.importer.relate import STEPPING
from yomori.importer.report import ImportReport
from yomori.importer.tasks import ACTIVE_STATUSES
from yomori.models import Example, Intake, Run, Task, Word, WordGloss

KIND = "example"
# 단어마다 두는 예문의 수. 노트의 예문, 내가 쓰거나 고친 예문도 여기에 든다. 에이전트는 모자란 만큼 쓴다(29).
EXAMPLES_PER_WORD = 3
# 한 작업에 묶는 단어의 수. 2026-11-29에 실제 Hermes(gpt-5.6-luna, 추론 medium)로 잰 값:
# 예문 하나씩(18)은 20개에 7.2k, 30개에 8.5k, 40개에 10.2k 토큰. 단어 하나에 358, 283, 255다.
# 모자란 만큼 여럿(29)은 20개(예문 50)에 10.3k와 11.0k, 30개(예문 75)에 13.3k였다.
# 답의 모양(키, ref)이 틀리면 묶음을 통째로 다시 시키므로 30에 두었다.
EXAMPLE_BATCH = 30
# v3: 방식 A는 예문마다 check_example을 부른다. 단어 10개면 예문 30개, 고쳐 쓴 것까지 도구 호출 60번 안에 든다.
EXAMPLE_BATCH_A = 10
# 어림 토큰. 29에서 잰 세 값에 맞춘 것이다. 호출마다 늘 실리는 것(Hermes의 글과 지시문), 단어마다의 입력,
# 예문마다의 답과 추론이다.
TOKENS_PER_TASK = 4400
TOKENS_PER_WORD = 40
TOKENS_PER_EXAMPLE = 110
# 같은 값(표기, 읽기, 뜻)의 단어에 예문을 묻는 횟수의 위. 답이 번번이 어긋나는 단어에 넣을 때마다 토큰을 쓰지 않으려는 것이다.
MAX_ASKS = 3


def word_hash(surface: str, reading: str, glosses: list[str]) -> str:
    """예문이 기대는 단어의 값(표기, 읽기, 뜻)의 지문. 이것이 달라지면 예문을 다시 쓴다."""
    text = json.dumps([surface, reading, glosses], ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def row_hash(row: dict[str, Any]) -> str:
    return word_hash(row["surface"], row["reading"], row["glosses"])


# 출력의 모양이 틀려 실패로 굳은 작업의 까닭. `agent/queue.py`의 `give_back`이 이 글로 적는다.
SHAPE_FAILURE = "출력의 모양이 맞지 않는다"


def kept(example: Example) -> bool:
    """에이전트가 덮지 않는 예문. 노트의 것과 내가 쓰거나 고친 것이다. 뜻이 바뀌어도 그대로 두고 수에 든다."""
    return example.note_order is not None or example.edited or example.written_by == "나"


def standing(examples: Sequence[Example], source_hash: str) -> tuple[list[Example], list[Example]]:
    """단어의 예문을 (수에 드는 것, 낡은 것)으로 가른다.

    수에 드는 것은 덮지 않는 예문과, 지금의 표기, 읽기, 뜻으로 쓴 에이전트의 예문이다.
    낡은 것은 그 뒤에 표기나 읽기나 뜻이 달라진 에이전트의 예문이다. 새 예문이 오면 이것부터 바꾼다.
    """
    current = [example for example in examples if kept(example) or example.source_hash == source_hash]
    return current, [example for example in examples if example not in current]


def examples_of(session: Session, word_ids: Sequence[int] | None = None) -> dict[int, list[Example]]:
    """단어마다의 예문. 단어 상세와 같은 차례(노트의 순서, 그다음 만든 차례)다."""
    query = select(Example).order_by(Example.note_order.is_(None), Example.note_order, Example.id)
    if word_ids is not None:
        query = query.where(Example.word_id.in_(word_ids))
    found: dict[int, list[Example]] = defaultdict(list)
    for example in session.scalars(query):
        found[example.word_id].append(example)
    return found


def example_row(
    word: Word, glosses: list[str], in_dict: bool = True, examples: Sequence[Example] = (),
) -> dict[str, Any]:
    """입력의 줄 하나. `count`는 써 줄 예문의 수, `existing`은 이미 있어 수에 드는 예문의 문장이다.

    사전에 없는 단어(웹에서 확인한 단어)는 품사를 싣지 않는다. 그 품사는 에이전트가 쓴 글이어서 품사의 이름으로
    활용을 가릴 수 없고, 품사가 있으면 사전에 있는 단어로 다룬다.
    """
    row = {"surface": word.surface, "reading": word.reading, "glosses": glosses, "pos": (word.pos or "") if in_dict else ""}
    current, _ = standing(examples, row_hash(row))
    return {**row, "count": EXAMPLES_PER_WORD - len(current), "existing": [example.sentence for example in current]}


def asked_for(row: dict[str, Any]) -> int:
    """그 줄이 써 달라고 한 예문의 수. 29 전에 올린 작업의 줄에는 `count`가 없고 하나였다."""
    return row.get("count", 1)


def web_words(session: Session) -> set[int]:
    """사전에 없어 웹에서 확인하고 넣은 단어."""
    return set(session.scalars(select(Intake.word_id).where(Intake.word_id.is_not(None), Intake.in_dict.is_(False))))


def times_asked(task: Task, word_ids: set[int]) -> dict[int, int]:
    """끝났거나 실패한 작업이 그 단어에 몇 번 물은 것으로 칠 것인가.

    끝난 작업은 달라고 한 만큼 받지 못한 단어(넣지 않은 예문이 있거나 모자라게 온 것)만 한 번으로 센다.
    잘 들어간 예문을 지운 것은 다시 묻는다.
    답의 모양이 틀려 굳은 작업은 다 물은 것으로, Hermes가 안 된 것(시간 초과, 실패 알림)으로 굳은 것은 한 번으로 센다.
    """
    ids = (task.target or {}).get("word", [])
    if task.status != "끝남":
        times = MAX_ASKS if (task.reason or "").startswith(SHAPE_FAILURE) else 1
        return {word_id: times for word_id in ids if word_id in word_ids}
    # 검사는 `agent/example.py`에 있고 그 파일이 이 파일을 가져다 쓴다. 그래서 여기서 불러온다.
    from yomori.agent.example import rejected

    return {word_id: 1 for word_id, _ in rejected(task) if word_id in word_ids}


def number_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{"ref": ref, **{key: value for key, value in row.items() if key != "ref"}} for ref, row in enumerate(rows, 1)]


def load_glosses(session: Session, word_ids: Sequence[int] | None = None) -> dict[int, list[str]]:
    query = select(WordGloss.word_id, WordGloss.gloss).order_by(WordGloss.position, WordGloss.id)
    if word_ids is not None:
        query = query.where(WordGloss.word_id.in_(word_ids))
    glosses: dict[int, list[str]] = defaultdict(list)
    for word_id, gloss in session.execute(query):
        glosses[word_id].append(gloss)
    return glosses


def waiting_words(session: Session, words: Sequence[Word] | None = None) -> list[tuple[int, dict[str, Any]]]:
    """예문을 쓸 단어의 (id, 입력의 줄). `words`를 주면 그 가운데에서만, 아니면 단어장 전체에서 고른다.

    수에 드는 예문(`standing`)이 `EXAMPLES_PER_WORD`보다 적은 단어다. 예문이 없는 단어, 하나나 둘인 단어,
    예문을 쓴 뒤에 표기나 읽기나 뜻이 달라진 단어가 그렇다. 아래는 올리지 않는다.
    - 표현, 뜻이 없는 단어, 화면에서 넣어 단계를 지나는 중인 단어
    - 대기 중이거나 받아 간 `example` 작업에 든 단어. 큐가 내줄 때 지금 값으로 맞춘다
    - 지금 값으로 이미 `MAX_ASKS`번 물어 예문을 받지 못한 단어(`times_asked`)
    """
    given = words is not None
    if words is None:
        words = session.scalars(select(Word).order_by(Word.id)).all()
        glosses = load_glosses(session)
    else:
        words = sorted(words, key=lambda word: word.id)
        glosses = load_glosses(session, [word.id for word in words])
    stepping = set(session.scalars(
        select(Intake.word_id).where(Intake.word_id.is_not(None), Intake.status.in_(STEPPING))
    ))
    from_web = web_words(session)
    examples = examples_of(session, [word.id for word in words] if given else None)
    candidates: dict[int, dict[str, Any]] = {}
    for word in words:
        # 표현에는 에이전트가 예문을 쓰지 않는다. 예문은 내가 노트에 적는다.
        if is_expression(word):
            continue
        row = example_row(word, glosses.get(word.id, []), word.id not in from_web, examples.get(word.id, ()))
        if not row["glosses"] or word.id in stepping or row["count"] <= 0:
            continue
        candidates[word.id] = row

    busy: set[int] = set()
    asked: Counter[tuple[int, str]] = Counter()
    for task in session.scalars(select(Task).where(Task.kind == KIND)):
        word_ids = (task.target or {}).get("word", [])
        if candidates.keys().isdisjoint(word_ids):
            continue
        if task.status in ACTIVE_STATUSES:
            busy.update(word_ids)
            continue
        rows = dict(zip(word_ids, task.input["words"]))
        for word_id, times in times_asked(task, set(candidates)).items():
            asked[word_id, row_hash(rows[word_id])] += times
    return [
        (word_id, row) for word_id, row in candidates.items()
        if word_id not in busy and asked[word_id, row_hash(row)] < MAX_ASKS
    ]


def example_batches(
    waiting: list[tuple[int, dict[str, Any]]], size: int | None = None,
) -> list[tuple[list[int], dict[str, Any]]]:
    """올릴 작업의 (대상 단어, 입력) 목록. 단어의 id 순으로 묶는다."""
    return [
        ([word_id for word_id, _ in group], {"words": number_rows([row for _, row in group])})
        for group in batched(waiting, size or EXAMPLE_BATCH)
    ]


def enqueue_examples(
    session: Session, words: Sequence[Word] | None = None, *, origin: str = "넣기", run: Run | None = None,
    report: ImportReport | None = None, now: datetime | None = None,
) -> int:
    """예문을 쓸 단어에 `example` 작업을 올린다. 올린 작업의 수를 돌려준다.

    넣기는 단어장 전체를 보고, 화면 입력은 단계를 마친 그 단어 하나를 준다.
    단어의 `agent_done`은 건드리지 않는다.
    """
    if report is not None:
        report.tasks.setdefault(KIND, 0)
    session.flush()
    size = EXAMPLE_BATCH_A if run is not None and run.mode == "A" else None
    batches = example_batches(waiting_words(session, words), size)
    for ids, payload in batches:
        task = Task(kind=KIND, input=payload, target={"word": ids}, status="대기", origin=origin, run=run)
        if now is not None:
            task.created_at = now
        session.add(task)
    if report is not None:
        report.tasks[KIND] += len(batches)
    return len(batches)


def refresh_rows(session: Session, task: Task) -> None:
    """작업의 줄을 지금의 표기, 읽기, 뜻, 품사, 써 줄 수, 있는 예문으로 맞춘다. 큐가 작업을 내주기 직전에 부른다.

    예문은 큐의 맨 뒤라 올린 뒤에 뜻 맞추기나 고침으로 값이 달라져 있을 수 있다. 지워진 단어의 줄은 그대로 둔다.
    29 전에 올린 작업(줄에 `count`가 없다)도 여기서 지금의 모양이 된다. 그 사이에 예문이 다 찬 단어도 하나는 묻는다.
    줄을 빼면 `target`과 `ref`의 차례가 어긋나기 때문이다. 넣을 때 모자란 만큼만 넣는다.
    """
    word_ids = (task.target or {}).get("word", [])
    words = {word.id: word for word in session.scalars(select(Word).where(Word.id.in_(word_ids)))}
    glosses = load_glosses(session, word_ids)
    examples = examples_of(session, word_ids)
    from_web = web_words(session)

    def now(word: Word) -> dict[str, Any]:
        row = example_row(word, glosses.get(word.id, []), word.id not in from_web, examples.get(word.id, ()))
        return {**row, "count": max(row["count"], 1)}

    rows = number_rows([
        now(words[word_id]) if word_id in words else row
        for word_id, row in zip(word_ids, task.input["words"])
    ])
    if rows != task.input["words"]:
        task.input = {**task.input, "words": rows}


def estimate_tokens(tasks: int, words: int, examples: int) -> int:
    return TOKENS_PER_TASK * tasks + TOKENS_PER_WORD * words + TOKENS_PER_EXAMPLE * examples


def print_rejected(session: Session) -> None:
    # 검사는 `agent/example.py`에 있고 그 파일이 이 파일을 가져다 쓴다. 그래서 여기서 불러온다.
    from yomori.agent.example import rejected

    for task in session.scalars(select(Task).where(Task.kind == KIND, Task.status == "끝남").order_by(Task.id)):
        for word_id, reason in rejected(task):
            word = session.get(Word, word_id)
            print(f"작업 {task.id}, {word or word_id}: {reason}")


def main() -> None:
    from sqlalchemy import func

    from yomori.db import make_engine

    parser = argparse.ArgumentParser(description="example 작업의 수와 어림 토큰을 잰다. 아무것도 고치지 않는다")
    parser.add_argument("--batch", type=int, default=EXAMPLE_BATCH, help="한 작업에 묶는 단어의 수")
    parser.add_argument("--rejected", action="store_true", help="끝난 작업의 답 가운데 넣지 않은 예문과 그 까닭을 보여 준다")
    args = parser.parse_args()
    engine = make_engine()
    try:
        with Session(engine) as session:
            total = session.scalar(select(func.count()).select_from(Word))
            waiting = waiting_words(session)
            if args.rejected:
                print_rejected(session)
    finally:
        engine.dispose()
    tasks = len(example_batches(waiting, args.batch))
    wanted = sum(row["count"] for _, row in waiting)
    by_count = Counter(row["count"] for _, row in waiting)
    print(f"단어 {total}개 가운데 예문을 쓸 단어 {len(waiting)}개, 쓸 예문 {wanted}개")
    if by_count:
        print("  " + ", ".join(f"{count}개를 쓸 단어 {by_count[count]}개" for count in sorted(by_count, reverse=True)))
    print(f"작업 {tasks}개(묶음 {args.batch}), 어림 {estimate_tokens(tasks, len(waiting), wanted):,} 토큰")


if __name__ == "__main__":
    main()

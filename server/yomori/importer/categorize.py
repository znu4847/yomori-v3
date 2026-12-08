"""`categorize` 작업의 입력을 만들고 넣기가 올리는 곳. 규칙은 `specs/workflow.md`의 "다시 넣을 때의 규칙"에 있다.

입력을 만드는 것(`categorize_batches`)은 넣기, 메모에서 옮긴 단어, 화면 입력의 카테고리 단계가 함께 쓴다.
"""
from itertools import batched
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from yomori.api.shapes import word_glosses
from yomori.importer.report import ImportReport
from yomori.importer.tasks import close_finished_runs, prune_words
from yomori.importer.words import ImportedWord
from yomori.models import Category, Run, SuggestedCategory, Task, Word

# 한 작업에 묶는 단어의 수. 카테고리 목록과 Hermes가 늘 싣는 글을 나눠 지게 하려는 것이다.
CATEGORIZE_BATCH = 30


def category_names(session: Session) -> list[str]:
    return sorted(session.scalars(select(Category.name)))


def suggested_names(session: Session) -> list[str]:
    """기다리고 있는 추천의 이름. 들어온 순서다. 목록에 보이지 않는(근거가 적은) 것도 든다."""
    return list(session.scalars(
        select(SuggestedCategory.name).where(SuggestedCategory.status == "대기").order_by(SuggestedCategory.id)
    ))


def categorize_batches(session: Session, words: list[Word]) -> list[tuple[list[int], dict[str, Any]]]:
    """올릴 작업의 (대상 단어, 입력) 목록. 고를 카테고리가 하나도 없으면 빈 목록이다."""
    names = category_names(session)
    if not names or not words:
        return []
    suggested = suggested_names(session)
    glosses = word_glosses(session, [word.id for word in words])
    return [([word.id for word in batch], {
        "categories": names, "suggested": suggested,
        "words": [{
            "ref": ref, "surface": word.surface, "reading": word.reading,
            "glosses": [line.gloss for line in glosses.get(word.id, ())], "pos": word.pos or "",
        } for ref, word in enumerate(batch, 1)],
    }) for batch in batched(words, CATEGORIZE_BATCH)]


def refresh_lists(session: Session, task: Task) -> None:
    """작업의 목록과 기다리는 추천을 지금의 것으로 맞춘다. 큐가 작업을 내주기 직전에 부른다.

    묶음은 한꺼번에 올라가므로, 올릴 때의 것만 실으면 앞의 묶음이 추천한 이름을 뒤의 묶음이 모른다.
    """
    names = category_names(session) or task.input["categories"]
    fresh = {"categories": names, "suggested": suggested_names(session), "words": task.input["words"]}
    if fresh != task.input:
        task.input = fresh


def enqueue_categorize(
    session: Session, run: Run, words: list[Word], changed: list[ImportedWord], report: ImportReport,
) -> None:
    """노트의 단어 가운데 바뀐 단어와, `categorize` 작업을 받은 적이 없는 단어를 묶어 올린다."""
    report.tasks.setdefault("categorize", 0)
    names = category_names(session)
    changed_ids = {item.word.id for item in changed}
    seen: set[int] = set()
    deleted = False
    for task in session.scalars(select(Task).where(Task.kind == "categorize").order_by(Task.id)):
        if task.status == "대기" and task.origin == "넣기":
            # 바뀐 단어는 대기 중인 묶음에서 빼고 새 묶음에 넣는다.
            if not prune_words(task, changed_ids):
                session.delete(task)
                deleted = True
                continue
            # 그 사이에 더한 카테고리가 부여 대상이 되도록 목록을 지금의 것으로 맞춘다.
            if names and task.input["categories"] != names:
                task.input = {**task.input, "categories": names}
        seen.update(task.target["word"])

    fresh = [word for word in words if word.id in changed_ids or word.id not in seen]
    # 고를 카테고리가 하나도 없으면 올리지 않는다. 카테고리가 생긴 뒤의 넣기에서 올라간다.
    for ids, payload in categorize_batches(session, fresh):
        session.add(Task(kind="categorize", input=payload, target={"word": ids}, status="대기", origin="넣기", run=run))
        report.tasks["categorize"] += 1
    if names:
        for word in fresh:
            word.agent_done = False
    if deleted:
        close_finished_runs(session)

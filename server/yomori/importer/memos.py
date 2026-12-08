"""넣기가 `memo` 작업을 올리는 곳. 규칙은 `specs/workflow.md`의 "다시 넣을 때의 규칙"에 있다.

새 메모와 원본이 바뀐 메모만 올린다. 무엇이 새것인지는 작업의 입력에 실린 원본으로 가린다.
그 메모에 가장 나중에 올린 작업의 원본이 지금의 원본과 같으면(대기, 진행 중, 끝남, 실패) 다시 올리지 않는다.
원본을 고쳤다가 되돌린 메모는 가장 나중의 작업이 고친 원본의 것이므로 다시 올라간다.
"""
from sqlalchemy import select
from sqlalchemy.orm import Session

from yomori.importer.report import ImportReport
from yomori.importer.tasks import close_finished_runs
from yomori.models import Memo, Run, Task

KIND = "memo"


def enqueue_memo_tasks(session: Session, run: Run, memos: dict[str, Memo], report: ImportReport) -> None:
    report.tasks.setdefault(KIND, 0)
    asked: dict[str, str] = {}
    deleted = False
    for task in session.scalars(select(Task).where(Task.kind == KIND).order_by(Task.id)):
        slug, original = task.input["slug"], task.input["original"]
        memo = memos.get(slug)
        # 대기 중인 작업은 지금의 노트에 맞춘다. 원본이 바뀐 메모의 옛 작업은 지운다.
        if task.status == "대기" and memo is not None and memo.original != original:
            session.delete(task)
            deleted = True
            continue
        asked[slug] = original

    for slug, memo in memos.items():
        # 정리본을 내가 고친 메모는 다시 만들지 않는다. 실행 기록에는 원본을 저장할 때 남겼다.
        if memo.edited or asked.get(slug) == memo.original:
            continue
        session.add(Task(
            kind=KIND, input={"slug": slug, "original": memo.original}, target={KIND: [slug]},
            status="대기", origin="넣기", run=run,
        ))
        report.tasks[KIND] += 1

    if deleted:
        session.flush()
        close_finished_runs(session)

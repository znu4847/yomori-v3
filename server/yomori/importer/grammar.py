"""읽은 문법 노트를 저장한다. `specs/workflow.md`의 "문법 노트".

문형은 (노트, 문형의 글)로 맞춘다. 노트에서 사라진 줄의 문형은 지운다. 단어와 달리 다른 곳에서 가리키지 않는다.
"""
from itertools import batched

from sqlalchemy import select
from sqlalchemy.orm import Session

from yomori import review
from yomori.importer.grammar_parse import GrammarFile
from yomori.importer.parse import fingerprint
from yomori.importer.report import ImportReport
from yomori.models import GrammarItem, GrammarNote, Run, Task

KIND = "grammar"
LINE = "줄"
CHECK_KIND = "check_grammar"
# 한 작업에 묶는 문형의 수
CHECK_GRAMMAR_BATCH = 60


def item_hash(pattern: str, meaning: str) -> str:
    """검사가 본 문형과 뜻의 지문."""
    return fingerprint(f"{pattern}\n{meaning}")


def stray_reason(reason: str, raw: str) -> str:
    """읽지 못한 줄의 후보에 적는 이유. 줄 번호를 넣지 않는다. 위에 줄이 더해져도 같은 후보다."""
    return f"{reason}: {raw.strip()}"


def save_items(session: Session, note: GrammarNote, file: GrammarFile, report: ImportReport) -> None:
    items = {item.pattern: item for item in note.items}
    for line in file.lines:
        item = items.pop(line.pattern, None)
        if item is None:
            session.add(GrammarItem(
                note=note, theme=line.theme, position=line.order, line=line.line,
                pattern=line.pattern, meaning=line.meaning,
            ))
            report.count(KIND, "created")
            continue
        item.theme, item.position, item.line = line.theme, line.order, line.line
        if item.meaning == line.meaning:
            report.count(KIND, "skipped")
        elif item.edited:
            report.keep(KIND, item.pattern, "뜻")
            report.count(KIND, "skipped")
        else:
            item.meaning = line.meaning
            # 뜻이 바뀌었으니 검사를 다시 한다. 열린 후보는 옛 뜻을 본 것이다.
            review.drop_open(session, item)
            report.count(KIND, "updated")
    for item in items.values():
        report.gone.append({"grammar": note.title, "pattern": item.pattern})
        session.delete(item)


def save_stray(session: Session, note: GrammarNote, file: GrammarFile) -> None:
    """문형으로 읽지 못한 줄을 노트의 후보로 올린다. 지금 없는 줄의 열린 후보는 지운다."""
    reasons = {stray_reason(stray.reason, stray.raw): stray for stray in file.stray}
    for fix in review.fixes_of(session, note, only_open=True):
        if fix.found_by == "코드" and fix.field == LINE and fix.reason not in reasons:
            session.delete(fix)
    review.sync_review(session, note, keep_note=False)
    for reason, stray in reasons.items():
        review.suspect(session, note, LINE, reason, found_by="코드", current=stray.raw.strip())


def save_grammar(session: Session, files: list[GrammarFile], report: ImportReport) -> None:
    notes = {note.file: note for note in session.scalars(select(GrammarNote))}
    for file in files:
        note = notes.pop(file.file, None)
        if note is None:
            note = GrammarNote(file=file.file, title=file.title, source_hash=file.source_hash)
            session.add(note)
        else:
            note.title, note.source_hash = file.title, file.source_hash
        session.flush()
        save_items(session, note, file, report)
        session.flush()
        save_stray(session, note, file)
    for note in notes.values():
        report.gone.append({"grammar": note.title})
        session.delete(note)
    session.flush()


def enqueue_check_grammar(session: Session, run: Run, report: ImportReport) -> None:
    """검사한 적이 없거나 그 뒤에 문형이나 뜻이 바뀐 문형을 `check_grammar` 작업으로 올린다.

    올리면서 지문(`checked_hash`)을 적는다. 고치지 않은 줄은 다시 넣어도 올라가지 않는다.
    내가 고친 문형(`edited`)은 올리지 않는다. 올려도 후보를 받지 않는다.
    """
    report.tasks.setdefault(CHECK_KIND, 0)
    for note in session.scalars(select(GrammarNote).order_by(GrammarNote.id)):
        session.refresh(note)
        waiting = [
            item for item in note.items
            if not item.edited and item.checked_hash != item_hash(item.pattern, item.meaning)
        ]
        for chunk in batched(waiting, CHECK_GRAMMAR_BATCH):
            session.add(Task(
                kind=CHECK_KIND, status="대기", origin="넣기", run=run,
                input={"note": note.title, "items": [
                    {"ref": ref, "theme": item.theme, "pattern": item.pattern, "meaning": item.meaning}
                    for ref, item in enumerate(chunk, 1)
                ]},
                target={"grammar_note": [note.id], "grammar_item": [item.id for item in chunk]},
            ))
            for item in chunk:
                item.checked_hash = item_hash(item.pattern, item.meaning)
            report.tasks[CHECK_KIND] += 1
    session.flush()

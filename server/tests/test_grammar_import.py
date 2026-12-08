import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from yomori.models import Fix, GrammarItem, GrammarNote


def make_note(session):
    note = GrammarNote(file="언어지식/문법/가.md", title="가", source_hash="h")
    item = GrammarItem(note=note, theme="조건", position=1, line=2, pattern="〜次第", meaning="~나름")
    session.add_all([note, item])
    session.flush()
    return note, item


def candidate(**target):
    return Fix(field="문형", reason="오타", note="오타", found_by="에이전트", **target)


def test_fix_needs_exactly_one_target(session):
    note, item = make_note(session)
    session.add_all([candidate(grammar_item_id=item.id), candidate(grammar_note_id=note.id)])
    session.flush()
    assert str(session.scalars(select(Fix).order_by(Fix.id)).first()) == "〜次第 · 문형 (대기)"

    for target in ({"grammar_item_id": item.id, "grammar_note_id": note.id}, {}):
        with pytest.raises(IntegrityError), session.begin_nested():
            session.add(candidate(**target))
            session.flush()


def test_same_pattern_twice_in_a_note_is_refused(session):
    note, _ = make_note(session)
    with pytest.raises(IntegrityError), session.begin_nested():
        session.add(GrammarItem(note=note, theme="조건", position=2, line=3, pattern="〜次第", meaning="다시"))
        session.flush()


def test_deleting_a_note_removes_items_and_candidates(session):
    note, item = make_note(session)
    session.add_all([candidate(grammar_item_id=item.id), candidate(grammar_note_id=note.id)])
    session.flush()
    session.delete(note)
    session.flush()
    session.expire_all()
    assert session.scalars(select(GrammarItem)).all() == []
    assert session.scalars(select(Fix)).all() == []


# 넣기 (Task 3)

from yomori.config import get_settings  # noqa: E402
from yomori.importer.run import run_import  # noqa: E402

from test_import_run import notes, write  # noqa: E402, F401

FILE = "언어지식/문법/가.md"


def items(session):
    session.expire_all()
    return list(session.scalars(select(GrammarItem).order_by(GrammarItem.position)))


def open_fixes(session):
    session.expire_all()
    return list(session.scalars(select(Fix).where(Fix.status == "대기").order_by(Fix.id)))


def test_import_saves_grammar_and_is_idempotent(session, notes):
    write(notes, FILE, "## 조건\n〜次第 ~나름\n〜まい\n")
    run = run_import(session, get_settings())

    note = session.scalars(select(GrammarNote)).one()
    assert (note.file, note.title) == (FILE, "가")
    [item] = items(session)
    assert (item.theme, item.position, item.line, item.pattern, item.meaning) == ("조건", 1, 2, "〜次第", "~나름")
    [fix] = open_fixes(session)
    assert (fix.grammar_note_id, fix.field, fix.found_by) == (note.id, "줄", "코드")
    assert (fix.reason, fix.current) == ("뜻이 없는 줄: 〜まい", "〜まい")
    assert note.needs_review and not item.needs_review
    assert run.report["counts"]["grammar"] == {"created": 1, "updated": 0, "skipped": 0}

    again = run_import(session, get_settings())
    assert [row.id for row in items(session)] == [item.id]
    assert len(open_fixes(session)) == 1
    assert again.report["counts"]["grammar"] == {"created": 0, "updated": 0, "skipped": 1}


def test_reimport_updates_removes_and_clears_code_candidates(session, notes):
    write(notes, FILE, "## 조건\n〜次第 ~나름\n〜まい\n")
    run_import(session, get_settings())
    [item] = items(session)
    session.add(Fix(grammar_item_id=item.id, field="뜻", reason="뜻이 좁다", note="뜻이 좁다", found_by="에이전트"))
    session.commit()

    write(notes, FILE, "## 가정\n〜とあれば ~라면\n〜次第 ~에 달려 있음\n")
    run = run_import(session, get_settings())
    rows = items(session)
    assert [(row.pattern, row.theme, row.position, row.line) for row in rows] == [
        ("〜とあれば", "가정", 1, 2), ("〜次第", "가정", 2, 3),
    ]
    assert rows[1].id == item.id and rows[1].meaning == "~에 달려 있음"
    # 뜻이 바뀐 문형의 열린 후보와 사라진 줄의 코드 후보는 지워진다
    assert open_fixes(session) == []
    assert not session.scalars(select(GrammarNote)).one().needs_review
    assert run.report["counts"]["grammar"] == {"created": 1, "updated": 1, "skipped": 0}

    (notes / FILE).unlink()
    run_import(session, get_settings())
    assert items(session) == [] and session.scalars(select(GrammarNote)).all() == []


def test_duplicate_pattern_does_not_stop_import(session, notes):
    write(notes, FILE, "## 가\n〜あ 하나\n〜あ 둘\n")
    run_import(session, get_settings())
    [item] = items(session)
    assert item.meaning == "하나"
    [fix] = open_fixes(session)
    assert (fix.grammar_note_id is not None, fix.reason) == (True, "같은 문형이 두 번 있다: 〜あ 둘")


def test_code_candidate_closed_as_right_is_not_raised_again_when_lines_shift(session, notes):
    from yomori import review

    write(notes, FILE, "## 가\n〜まい\n")
    run_import(session, get_settings())
    [fix] = open_fixes(session)
    review.confirm(session, fix)
    session.commit()
    write(notes, FILE, "## 가\n〜あ 뜻\n〜まい\n")
    run_import(session, get_settings())
    assert open_fixes(session) == []


def test_item_edited_in_admin_keeps_its_meaning(session, notes):
    write(notes, FILE, "## 가\n〜あ 하나\n")
    run_import(session, get_settings())
    [item] = items(session)
    item.meaning, item.edited = "내가 고친 뜻", True
    session.commit()
    write(notes, FILE, "## 가\n〜あ 노트의 새 뜻\n")
    run = run_import(session, get_settings())
    assert items(session)[0].meaning == "내가 고친 뜻"
    assert {"kind": "grammar", "label": "〜あ", "note": "뜻"} in run.report["kept_edited"]


def test_notes_without_grammar_folder_import_as_before(session, notes):
    write(notes, "어휘/시간.md", "とっくに 벌써\n")
    run = run_import(session, get_settings())
    assert run.report["counts"]["grammar"] == {"created": 0, "updated": 0, "skipped": 0}
    assert session.scalars(select(GrammarNote)).all() == []

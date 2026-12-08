import pytest
from sqlalchemy import select

from yomori import review
from yomori.agent import queue
from yomori.agent.kinds import HANDLERS, OutputError
from yomori.config import get_settings
from yomori.db import utc_now
from yomori.importer.run import run_import
from yomori.models import Fix, GrammarItem, GrammarNote, Run, Task

from test_import_run import notes, write  # noqa: F401

FILE = "언어지식/문법/가.md"
NOTE = "## 부정\n〜なばならない ~해야 한다\n〜にかたくない ~하는 것이 제일이다\n〜まい ~하지 않겠다\n"
KIND = "check_grammar"


def tasks(session):
    session.expire_all()
    return list(session.scalars(select(Task).where(Task.kind == KIND).order_by(Task.id)))


def items(session):
    session.expire_all()
    return list(session.scalars(select(GrammarItem).order_by(GrammarItem.position)))


def open_fixes(session):
    session.expire_all()
    return list(session.scalars(select(Fix).where(Fix.status == "대기").order_by(Fix.id)))


def suspect(ref, field, reason="틀렸다", suggestion=""):
    return {"ref": ref, "field": field, "reason": reason, "suggestion": suggestion}


def claimed(session):
    task = queue.claim(session, get_settings(), utc_now(), [KIND])["task"]
    return session.get(Task, task["id"])


def test_enqueue_only_unchecked_items(session, notes):
    write(notes, FILE, NOTE)
    run = run_import(session, get_settings())
    [task] = tasks(session)
    rows = items(session)
    assert task.input == {"note": "가", "items": [
        {"ref": 1, "theme": "부정", "pattern": "〜なばならない", "meaning": "~해야 한다"},
        {"ref": 2, "theme": "부정", "pattern": "〜にかたくない", "meaning": "~하는 것이 제일이다"},
        {"ref": 3, "theme": "부정", "pattern": "〜まい", "meaning": "~하지 않겠다"},
    ]}
    assert task.target == {"grammar_note": [rows[0].note_id], "grammar_item": [row.id for row in rows]}
    assert (task.status, task.origin, task.run_id) == ("대기", "넣기", run.id)
    assert run.report["tasks"][KIND] == 1 and run.finished_at is None

    again = run_import(session, get_settings())
    assert len(tasks(session)) == 1 and again.report["tasks"][KIND] == 0

    write(notes, FILE, NOTE.replace("~하지 않겠다", "~하지 않을 것이다"))
    run_import(session, get_settings())
    assert [[row["pattern"] for row in task.input["items"]] for task in tasks(session)][1] == ["〜まい"]


def test_enqueue_splits_long_notes(session, notes, monkeypatch):
    monkeypatch.setattr("yomori.importer.grammar.CHECK_GRAMMAR_BATCH", 2)
    write(notes, FILE, NOTE)
    run_import(session, get_settings())
    assert [[row["ref"] for row in task.input["items"]] for task in tasks(session)] == [[1, 2], [1]]


def test_result_makes_candidates(session, notes):
    write(notes, FILE, NOTE)
    run = run_import(session, get_settings())
    task = claimed(session)
    outcome = queue.result(session, task.id, {"suspects": [
        suspect(1, "pattern", "〜ねばならない의 오타다", "~ねばならない"),
        suspect(2, "meaning", "다른 문형의 뜻이다", "~하기 어렵지 않다"),
        suspect(3, "line", "한 줄에 문형이 둘이다", "쓰지 않는 제안"),
        suspect(0, "line", "제목이 빠진 듯하다"),
    ]}, 100, utc_now())
    assert outcome.status == 200

    first, second, third = items(session)
    note = session.scalars(select(GrammarNote)).one()
    found = [(fix.target, fix.field, fix.current, fix.suggestion, fix.found_by) for fix in open_fixes(session)]
    assert found == [
        (first, "문형", "〜なばならない", "〜ねばならない", "에이전트"),
        (second, "뜻", "~하는 것이 제일이다", "~하기 어렵지 않다", "에이전트"),
        (third, "줄", None, None, "에이전트"),
        (note, "줄", None, None, "에이전트"),
    ]
    assert all(target.needs_review for target in (first, second, third, note))
    assert first.review_note == "문형: 〜ねばならない의 오타다 (제안: 〜ねばならない)"
    assert tasks(session)[0].status == "끝남"
    assert session.get(Run, run.id).finished_at is not None


@pytest.mark.parametrize("bad", [
    suspect(4, "pattern", suggestion="〜あ"),
    suspect(-1, "line"),
    suspect("1", "pattern", suggestion="〜あ"),
    suspect(1, "reading", suggestion="あ"),
    suspect(1, "pattern", reason=" ", suggestion="〜あ"),
    suspect(1, "meaning", suggestion="한 줄\n두 줄"),
    suspect(1, "pattern", suggestion=None),
    suspect(0, "meaning", suggestion="뜻"),
    {"ref": 1, "field": "pattern", "reason": "틀렸다"},
])
def test_bad_answers_are_rejected(session, notes, bad):
    write(notes, FILE, NOTE)
    run_import(session, get_settings())
    [task] = tasks(session)
    with pytest.raises(OutputError):
        HANDLERS[KIND].check(task, {"suspects": [bad]})
    with pytest.raises(OutputError):
        HANDLERS[KIND].check(task, {"suspects": {}})


def test_line_candidate_may_leave_the_suggestion_empty(session, notes):
    # 줄의 후보는 고칠 값이 없다. 실제 Hermes가 빈 글 대신 null을 적거나 칸을 빼고 답한 일이 있다(38의 사본).
    write(notes, FILE, NOTE)
    run_import(session, get_settings())
    task = claimed(session)
    outcome = queue.result(session, task.id, {"suspects": [
        suspect(3, "line", "한 줄에 문형이 둘이다", None),
        {"ref": 0, "field": "line", "reason": "제목이 빠진 듯하다"},
    ]}, 100, utc_now())
    assert outcome.status == 200
    assert [(fix.field, fix.suggestion) for fix in open_fixes(session)] == [("줄", None), ("줄", None)]


def test_closed_and_same_value_candidates_are_not_raised(session, notes):
    write(notes, FILE, NOTE)
    run_import(session, get_settings())
    task = claimed(session)
    answer = {"suspects": [suspect(1, "pattern", "오타다", "〜ねばならない"), suspect(3, "meaning", "같다", "~하지 않겠다")]}
    HANDLERS[KIND].apply(session, task, answer)
    [fix] = open_fixes(session)  # 제안이 지금 값과 같은 것은 올리지 않는다
    review.confirm(session, fix)
    session.commit()
    HANDLERS[KIND].apply(session, task, answer)
    assert open_fixes(session) == []


def test_answer_for_a_line_changed_meanwhile_is_skipped(session, notes):
    write(notes, FILE, NOTE)
    run_import(session, get_settings())
    task = claimed(session)
    write(notes, FILE, NOTE.replace("~해야 한다", "~하지 않으면 안 된다"))
    run_import(session, get_settings())
    HANDLERS[KIND].apply(session, session.get(Task, task.id), {"suspects": [suspect(1, "meaning", "좁다", "~해야 한다")]})
    assert open_fixes(session) == []


def test_edited_items_are_not_sent(session, notes):
    write(notes, FILE, NOTE)
    run_import(session, get_settings())
    for task in tasks(session):
        session.delete(task)
    first = items(session)[0]
    first.edited, first.checked_hash = True, None
    session.commit()
    run_import(session, get_settings())
    assert tasks(session) == []


def test_failed_task_is_asked_again_on_the_next_import(session, notes):
    # 세 번 모두 틀린 모양으로 답해 실패로 굳은 작업의 문형은 검사를 받지 못한 것이다. 다음 넣기가 다시 올린다.
    write(notes, FILE, NOTE)
    run_import(session, get_settings())
    first, second, third = items(session)
    for _ in range(3):
        task = claimed(session)
        assert queue.result(session, task.id, {"suspects": {}}, 10, utc_now()).status == 400
    assert [task.status for task in tasks(session)] == ["실패"]
    assert [item.checked_hash for item in items(session)] == [None, None, None]

    run_import(session, get_settings())
    again = tasks(session)
    assert [task.status for task in again] == ["실패", "대기"]
    assert again[1].target["grammar_item"] == [first.id, second.id, third.id]


def test_failed_task_does_not_reopen_a_value_i_approved(session, notes):
    # 받아 간 사이에 값이 바뀐 문형(내가 승인해 고친 것)의 지문은 실패가 지우지 않는다.
    write(notes, FILE, NOTE)
    run_import(session, get_settings())
    first, second, third = items(session)
    first.pattern, first.checked_hash = "〜ねばならない", "approved"
    session.commit()
    for _ in range(3):
        task = claimed(session)
        queue.result(session, task.id, {"suspects": {}}, 10, utc_now())
    assert [item.checked_hash for item in items(session)] == ["approved", None, None]


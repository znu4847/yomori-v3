"""문형의 고칠 후보: 승인하면 데이터베이스가 고쳐지고, 같은 고침이 노트의 그 줄에만 들어간다."""
from unicodedata import normalize

import pytest
from sqlalchemy import select

from test_fixes import apply_to_notes, client, reimport  # noqa: F401
from test_import_run import notes, write  # noqa: F401
from yomori import review
from yomori.config import get_settings
from yomori.importer.run import run_import
from yomori.models import Fix, GrammarItem, GrammarNote, Task

FILE = "언어지식/문법/가.md"
NOTE = "## 부정\n〜なばならない ~해야 한다\n~にかたくない ~하는 것이 제일이다  \n"


def items(session):
    session.expire_all()
    return list(session.scalars(select(GrammarItem).order_by(GrammarItem.position)))


def imported(session, notes, text=NOTE):
    write(notes, FILE, text)
    run_import(session, get_settings())
    return items(session)


def suspect(session, target, field, suggestion=None, reason="틀렸다"):
    fix = review.suspect(session, target, field, reason, found_by="에이전트", suggestion=suggestion)
    session.commit()
    return fix


def lines(notes):
    return (notes / FILE).read_bytes().decode("utf-8").split("\n")


def grammar_tasks(session):
    return session.scalars(select(Task).where(Task.kind == "check_grammar")).all()


def test_apply_pattern_fix_end_to_end(session, notes, client):
    first, second = imported(session, notes)
    fix = suspect(session, first, "문형", "〜ねばならない")
    tasks = len(grammar_tasks(session))

    answer = client.post(f"/api/fixes/{fix.id}/apply", json={"value": "~ねばならない"})
    assert answer.status_code == 200, answer.text
    assert answer.json() == {
        "id": fix.id, "status": "고침", "kind": "grammar", "grammar_id": first.id, "merged": False,
        "note_status": "대기", "note_reason": None, "needs_review": False,
    }
    session.expire_all()
    assert (first.pattern, first.id) == ("〜ねばならない", items(session)[0].id)
    assert (fix.status, fix.fixed, fix.note_status) == ("고침", "〜ねばならない", "대기")
    assert fix.note_lines == [{
        "file": FILE, "line": 2, "before": "〜なばならない ~해야 한다", "after": "〜ねばならない ~해야 한다",
    }]
    [pending] = client.get("/api/fixes/pending").json()["items"]
    assert (pending["label"], pending["field"], pending["from"], pending["to"]) == (
        "〜ねばならない", "문형", "〜なばならない", "〜ねばならない",
    )

    assert apply_to_notes(notes, client) == ["apply"]
    assert lines(notes) == ["## 부정", "〜ねばならない ~해야 한다", "~にかたくない ~하는 것이 제일이다  ", ""]
    assert reimport(session) == (0, 0, 0, 0)
    session.expire_all()
    assert fix.note_status == "적용함"
    assert [item.id for item in items(session)] == [first.id, second.id]
    assert len(grammar_tasks(session)) == tasks


def test_meaning_fix_keeps_pattern_bytes(session, notes, client):
    _, second = imported(session, notes)
    fix = suspect(session, second, "뜻", "~하기 어렵지 않다")
    assert client.post(f"/api/fixes/{fix.id}/apply", json={"value": " ~하기 어렵지 않다 "}).status_code == 200
    session.expire_all()
    assert second.meaning == "~하기 어렵지 않다"
    assert apply_to_notes(notes, client) == ["apply"]
    # 반각 물결과 줄 끝의 공백 둘이 그대로다
    assert lines(notes)[2] == "~にかたくない ~하기 어렵지 않다  "


def test_reimport_before_sync_keeps_item_and_fix(session, notes, client):
    first, second = imported(session, notes)
    fix = suspect(session, first, "문형", "〜ねばならない")
    other = suspect(session, second, "뜻", "~하기 어렵지 않다")
    assert client.post(f"/api/fixes/{fix.id}/apply", json={"value": "〜ねばならない"}).status_code == 200
    tasks = len(grammar_tasks(session))

    assert reimport(session) == (0, 0, 0, 0)
    session.expire_all()
    rows = items(session)
    assert [(row.id, row.pattern) for row in rows] == [(first.id, "〜ねばならない"), (second.id, "〜にかたくない")]
    assert (fix.status, fix.note_status) == ("고침", "대기")
    # 고치지 않은 줄의 열린 후보는 그대로다
    assert [row.id for row in review.fixes_of(session, second, only_open=True)] == [other.id]
    assert len(grammar_tasks(session)) == tasks
    assert lines(notes)[1] == "〜なばならない ~해야 한다"


def test_line_changed_by_hand_is_not_touched(session, notes, client):
    first, _ = imported(session, notes)
    fix = suspect(session, first, "문형", "〜ねばならない")
    assert client.post(f"/api/fixes/{fix.id}/apply", json={"value": "〜ねばならない"}).status_code == 200
    write(notes, FILE, NOTE.replace("〜なばならない", "〜ねばならぬ"))

    assert apply_to_notes(notes, client) == ["failed"]
    assert lines(notes)[1] == "〜ねばならぬ ~해야 한다"
    session.expire_all()
    assert fix.note_status == "적용 못 함"
    fix_id = fix.id
    run_import(session, get_settings())
    session.expire_all()
    # 손으로 고친 줄이 이긴다. 고쳤던 문형은 노트에 없으므로 그 후보와 함께 사라지고, 손으로 적은 문형이 새로 들어온다.
    assert session.get(Fix, fix_id) is None
    assert lines(notes)[1] == "〜ねばならぬ ~해야 한다"
    assert [item.pattern for item in items(session)] == ["〜ねばならぬ", "〜にかたくない"]
    assert client.get("/api/fixes/pending").json()["items"] == []


def test_line_and_note_candidates_are_closed_as_right_only(session, notes, client):
    first, _ = imported(session, notes)
    note = session.scalars(select(GrammarNote)).one()
    line = suspect(session, first, "줄", reason="한 줄에 문형이 둘이다")
    whole = suspect(session, note, "줄", reason="제목이 빠진 듯하다")
    for fix in (line, whole):
        assert client.post(f"/api/fixes/{fix.id}/apply", json={"value": "x"}).status_code == 409
    session.expire_all()
    assert first.needs_review and note.needs_review

    assert client.post(f"/api/fixes/{line.id}/confirm").json() == {"id": line.id, "status": "맞음", "needs_review": False}
    assert client.post(f"/api/fixes/{whole.id}/confirm").json() == {"id": whole.id, "status": "맞음", "needs_review": False}


def test_bad_values_are_refused(session, notes, client):
    first, second = imported(session, notes)
    fix = suspect(session, first, "문형", "〜ねばならない")
    for value in ("", "  ", "〜ねば ならない", "〜にかたくない", "〜なばならない", None, 3):
        answer = client.post(f"/api/fixes/{fix.id}/apply", json={"value": value})
        assert answer.status_code == 400, value
    assert client.post(f"/api/fixes/{fix.id}/apply", json={"value": "〜にかたくない"}).json()["message"] == "같은 문형이 이미 있다"
    meaning = suspect(session, second, "뜻", "~하기 어렵지 않다")
    for value in ("", "한 줄\n두 줄", "~하는 것이 제일이다"):
        assert client.post(f"/api/fixes/{meaning.id}/apply", json={"value": value}).status_code == 400, value
    session.expire_all()
    assert (first.pattern, second.meaning) == ("〜なばならない", "~하는 것이 제일이다")


def test_same_line_text_elsewhere_cannot_be_told_apart(session, notes, client):
    # 테마가 달라도 같은 글의 줄이 둘이면 어느 줄인지 가릴 수 없다. 둘째 줄은 읽을 때 "같은 문형이 두 번"으로 빠진다.
    first, = imported(session, notes, "## 가\n〜あ 뜻\n## 나\n〜あ 뜻\n")
    fix = suspect(session, first, "뜻", "새 뜻")
    answer = client.post(f"/api/fixes/{fix.id}/apply", json={"value": "새 뜻"})
    assert answer.status_code == 409
    session.expire_all()
    assert first.meaning == "뜻" and fix.status == "대기"


def test_two_fixes_on_one_line_apply_in_order(session, notes, client):
    first, _ = imported(session, notes)
    pattern = suspect(session, first, "문형", "〜ねばならない")
    meaning = suspect(session, first, "뜻", "~하지 않으면 안 된다")
    assert client.post(f"/api/fixes/{pattern.id}/apply", json={"value": "〜ねばならない"}).status_code == 200
    assert client.post(f"/api/fixes/{meaning.id}/apply", json={"value": "~하지 않으면 안 된다"}).status_code == 200
    session.expire_all()
    assert meaning.note_lines[0]["before"] == "〜ねばならない ~해야 한다"
    assert apply_to_notes(notes, client) == ["apply", "apply"]
    assert lines(notes)[1] == "〜ねばならない ~하지 않으면 안 된다"
    assert reimport(session) == (0, 0, 0, 0)


def test_sibling_candidates_on_the_same_field_close_with_the_fix(session, notes, client):
    first, _ = imported(session, notes)
    one = suspect(session, first, "문형", "〜ねばならない", reason="오타다")
    two = suspect(session, first, "문형", "〜ねばならぬ", reason="글자가 바뀌었다")
    assert client.post(f"/api/fixes/{one.id}/apply", json={"value": "〜ねばならない"}).status_code == 200
    session.expire_all()
    assert (two.status, two.note_status, two.note_lines) == ("고침", "해당 없음", None)
    assert not first.needs_review


def test_fix_list_shape(session, notes, client):
    first, _ = imported(session, notes)
    note = session.scalars(select(GrammarNote)).one()
    one = suspect(session, first, "문형", "〜ねばならない", reason="오타다")
    two = suspect(session, note, "줄", reason="제목이 빠진 듯하다")
    found = {row["id"]: row for row in client.get("/api/fixes").json()["items"]}
    assert found[one.id] == {
        "id": one.id, "kind": "grammar", "word": None, "kanji": None,
        "grammar": {
            "id": first.id, "pattern": "〜なばならない", "meaning": "~해야 한다", "theme": "부정", "note": "가",
            "note_id": first.note_id,
        },
        "grammar_note": None,
        "field": "문형", "current": "〜なばならない", "suggestion": "〜ねばならない", "reason": "오타다",
        "found_by": "에이전트", "status": "대기", "fixable": True,
    }
    assert found[two.id] == {
        "id": two.id, "kind": "grammar_note", "word": None, "kanji": None, "grammar": None,
        "grammar_note": {"id": note.id, "title": "가"},
        "field": "줄", "current": None, "suggestion": None, "reason": "제목이 빠진 듯하다",
        "found_by": "에이전트", "status": "대기", "fixable": False,
    }


@pytest.mark.parametrize("line, field, value, after", [
    # 전각 공백이나 탭으로 가른 줄, 뜻 안에 공백이 둘인 줄도 넣기가 읽는 줄이다. 고침도 받는다.
    ("〜べき\u3000~하기 위해", "문형", "〜べく", "〜べく\u3000~하기 위해"),
    ("〜べき\t~하기 위해", "문형", "〜べく", "〜べく\t~하기 위해"),
    ("〜べき ~하기  위해", "문형", "〜べく", "〜べく ~하기  위해"),
    ("〜べき\u3000~하기 위해", "뜻", "~해야 할", "〜べき\u3000~해야 할"),
])
def test_lines_the_import_reads_can_be_fixed(session, notes, client, line, field, value, after):
    first, = imported(session, notes, f"## 가\n{line}\n")
    fix = suspect(session, first, field, value)
    answer = client.post(f"/api/fixes/{fix.id}/apply", json={"value": value})
    assert answer.status_code == 200, answer.text
    assert apply_to_notes(notes, client) == ["apply"]
    assert lines(notes)[1] == after
    assert reimport(session) == (0, 0, 0, 0)
    assert [item.id for item in items(session)] == [first.id]


def test_value_is_normalized_the_way_the_import_reads_it(session, notes, client):
    # 풀어 쓴 꼴(NFD)의 문형, 공백이 이어진 뜻을 그대로 넣으면 다시 넣을 때 다른 값으로 읽혀 문형이 새로 생긴다.
    first, second = imported(session, notes, "## 가\n〜かてら ~하는 김에\n〜まい ~하지 않겠다\n")
    pattern = suspect(session, first, "문형", "〜がてら")
    meaning = suspect(session, second, "뜻", "~하지 않을 것이다")
    assert client.post(f"/api/fixes/{pattern.id}/apply", json={"value": normalize("NFD", "〜がてら")}).status_code == 200
    assert client.post(f"/api/fixes/{meaning.id}/apply", json={"value": "~하지  않을\u3000것이다"}).status_code == 200
    session.expire_all()
    assert (first.pattern, second.meaning) == ("〜がてら", "~하지 않을 것이다")
    assert apply_to_notes(notes, client) == ["apply", "apply"]
    assert lines(notes)[1:3] == ["〜がてら ~하는 김에", "〜まい ~하지 않을 것이다"]
    assert reimport(session) == (0, 0, 0, 0)
    assert [item.id for item in items(session)] == [first.id, second.id]


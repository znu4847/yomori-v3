"""문형의 체크(44). 익숙하지 않은 문형에 표시를 두고 문법 페이지에서 그것만 본다."""
from alembic import command
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from test_admin import BACKEND_OPTIONS
from test_agent_queue import client, clock  # noqa: F401
from test_fixes import apply_to_notes, reimport  # noqa: F401
from test_import_run import notes, write  # noqa: F401
from yomori import review
from yomori.config import get_settings
from yomori.importer.run import run_import
from yomori.models import GrammarItem, GrammarNote

FILE = "언어지식/문법/가.md"


def items(session):
    session.expire_all()
    return list(session.scalars(select(GrammarItem).order_by(GrammarItem.position)))


def make_item(session):
    note = GrammarNote(file=FILE, title="가", source_hash="h")
    item = GrammarItem(note=note, theme="조건", position=1, line=2, pattern="〜次第", meaning="~나름")
    session.add_all([note, item])
    session.commit()
    return note, item


def test_migration_adds_unmarked_columns_to_existing_items(database):
    config, engine = database
    command.downgrade(config, "0018")
    with engine.begin() as connection:
        connection.execute(text(
            "INSERT INTO grammar_note (id, file, title, source_hash, edited, needs_review, created_at, updated_at)"
            " VALUES (1, 'f', 't', 'h', 0, 0, '2026-12-01 00:00:00', '2026-12-01 00:00:00')"
        ))
        connection.execute(text(
            "INSERT INTO grammar_item (id, note_id, theme, position, line, pattern, meaning, edited, needs_review,"
            " created_at, updated_at) VALUES (5, 1, '가', 1, 2, '〜次第', '~나름', 0, 0,"
            " '2026-12-01 00:00:00', '2026-12-01 00:00:00')"
        ))
    command.upgrade(config, "head")
    with Session(engine) as session:
        item = session.get(GrammarItem, 5)
        assert (item.pattern, item.marked, item.marked_at) == ("〜次第", False, None)


def test_new_item_is_unmarked(session):
    _, item = make_item(session)
    session.expire_all()
    assert (item.marked, item.marked_at) == (False, None)


def test_mark_and_unmark_an_item(session, client):
    note, item = make_item(session)
    answer = client.put(f"/api/grammar/items/{item.id}/mark", json={"marked": True})
    assert answer.status_code == 200, answer.text
    assert answer.json() == {"id": item.id, "marked": True}
    session.expire_all()
    assert item.marked and item.marked_at is not None
    # 체크는 내가 고친 것이 아니다. 다시 넣을 때 뜻을 지키는 표시(edited)를 켜지 않는다
    assert not item.edited
    [theme] = client.get(f"/api/grammar/{note.id}").json()["themes"]
    assert theme["items"][0]["marked"] is True

    # 이미 켜져 있어도 된다. 시각은 처음 켠 때다
    first = item.marked_at
    assert client.put(f"/api/grammar/items/{item.id}/mark", json={"marked": True}).json()["marked"] is True
    session.expire_all()
    assert item.marked_at == first

    answer = client.put(f"/api/grammar/items/{item.id}/mark", json={"marked": False})
    assert answer.json() == {"id": item.id, "marked": False}
    session.expire_all()
    assert (item.marked, item.marked_at) == (False, None)
    assert client.get(f"/api/grammar/{note.id}").json()["themes"][0]["items"][0]["marked"] is False


def test_mark_refuses_bad_bodies_and_unknown_items(session, client):
    _, item = make_item(session)
    for body in ({}, {"marked": "yes"}, {"marked": 1}, {"marked": None}, ["marked"]):
        answer = client.put(f"/api/grammar/items/{item.id}/mark", json=body)
        assert answer.status_code == 400 and answer.json()["code"] == "invalid", body
    answer = client.put("/api/grammar/items/999/mark", json={"marked": True})
    assert answer.status_code == 404 and answer.json()["code"] == "not_found"
    session.expire_all()
    assert not item.marked


def mark(client, item, marked=True):
    assert client.put(f"/api/grammar/items/{item.id}/mark", json={"marked": marked}).status_code == 200


def test_mark_survives_reimport_and_goes_with_a_removed_line(session, notes, client):
    write(notes, FILE, "## 조건\n〜次第 ~나름\n〜とあれば ~라면\n")
    run_import(session, get_settings())
    first, second = items(session)
    mark(client, first)
    mark(client, second)

    # 같은 줄을 다시 넣고, 뜻과 테마와 차례가 바뀌어도 같은 문형이면 체크가 남는다
    write(notes, FILE, "## 가정\n〜とあれば ~라면\n## 조건\n〜次第 ~에 달려 있음\n")
    run_import(session, get_settings())
    rows = items(session)
    assert [(row.id, row.pattern, row.marked) for row in rows] == [
        (second.id, "〜とあれば", True), (first.id, "〜次第", True),
    ]

    # 노트에서 사라진 줄은 체크와 함께 사라진다. 같은 글을 다시 적어도 새 문형이고 체크가 없다
    write(notes, FILE, "## 조건\n〜次第 ~에 달려 있음\n")
    run_import(session, get_settings())
    assert [(row.pattern, row.marked) for row in items(session)] == [("〜次第", True)]
    write(notes, FILE, "## 조건\n〜次第 ~에 달려 있음\n〜とあれば ~라면\n")
    run_import(session, get_settings())
    assert [(row.pattern, row.marked) for row in items(session)] == [("〜次第", True), ("〜とあれば", False)]


def test_mark_survives_an_approved_pattern_fix(session, notes, client):
    write(notes, FILE, "## 부정\n〜なばならない ~해야 한다\n")
    run_import(session, get_settings())
    [item] = items(session)
    mark(client, item)
    fix = review.suspect(session, item, "문형", "틀렸다", found_by="에이전트", suggestion="〜ねばならない")
    session.commit()
    assert client.post(f"/api/fixes/{fix.id}/apply", json={"value": "〜ねばならない"}).status_code == 200

    # 노트에 적용하기 전에 다시 넣어도, 적용한 뒤에 다시 넣어도 같은 문형이고 체크가 남는다
    reimport(session)
    assert [(row.id, row.pattern, row.marked) for row in items(session)] == [(item.id, "〜ねばならない", True)]
    assert apply_to_notes(notes, client) == ["apply"]
    reimport(session)
    assert [(row.id, row.pattern, row.marked) for row in items(session)] == [(item.id, "〜ねばならない", True)]


def test_admin_edit_keeps_the_mark(database):
    from yomori.main import create_app

    with TestClient(create_app(), backend_options=BACKEND_OPTIONS) as admin, Session(database[1]) as session:
        note, item = make_item(session)
        assert admin.put(f"/api/grammar/items/{item.id}/mark", json={"marked": True}).status_code == 200
        form = admin.get(f"/admin/grammar-item/edit/{item.id}").text
        assert 'name="marked"' not in form and 'name="marked_at"' not in form
        fields = {"note": str(note.id), "theme": "조건", "position": "1", "line": "2", "pattern": "〜次第",
                  "meaning": "내가 고친 뜻"}
        response = admin.post(f"/admin/grammar-item/edit/{item.id}", data=fields, follow_redirects=False)
        assert response.status_code == 302, response.text
        session.expire_all()
        assert (item.meaning, item.edited, item.marked) == ("내가 고친 뜻", True, True)
        assert item.marked_at is not None

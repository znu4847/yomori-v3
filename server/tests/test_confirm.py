"""넣기에서 확정하기: 넣기 하나의 확정할 것과 관련어·예문의 맞음과 지우기. 명세 "화면/v3 노트 넣기"."""

from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from helpers import BACKEND_OPTIONS
from yomori.db import utc_now
from yomori.main import create_app
from yomori.models import Example, Fix, Run, Task, Word, WordRelation


@pytest.fixture
def client(session):
    with TestClient(create_app(), backend_options=BACKEND_OPTIONS) as client:
        yield client


def made(session):
    """앞 넣기(#1)와 뒤 넣기(#2). 뒤 넣기가 시작한 뒤에 생긴 것만 뒤 넣기의 것이다."""
    now = utc_now()
    first = Run(mode="C", report={}, started_at=now - timedelta(hours=2))
    second = Run(mode="C", report={}, started_at=now - timedelta(hours=1))
    a = Word(surface="勘案", reading="かんあん", source="책")
    b = Word(surface="考慮", reading="こうりょ", source="책")
    c = Word(surface="配慮", reading="はいりょ", source="책")
    session.add_all([first, second, a, b, c])
    session.flush()
    inside = now - timedelta(minutes=30)
    before = now - timedelta(minutes=90)
    rows = {
        "fix": Fix(word=a, field="뜻", current="감안", suggestion="헤아림", reason="뜻이 좁다", note="",
                   found_by="에이전트", created_at=inside),
        "closed": Fix(word=b, field="뜻", current="고려", suggestion="생각", reason="닫힌 것", note="",
                      found_by="에이전트", status="맞음", created_at=inside),
        "old_fix": Fix(word=c, field="뜻", current="배려", suggestion="마음씀", reason="앞 넣기", note="",
                       found_by="에이전트", created_at=before),
        "relation": WordRelation(word_a=a, word_b=b, kind="유의", note="둘 다 헤아린다", created_by="에이전트",
                                 created_at=inside),
        "mine": WordRelation(word_a=a, word_b=c, kind="유의", note=None, created_by="나", created_at=inside),
        "example": Example(word=a, sentence="事情を勘案する。", reading="じじょうをかんあんする。", korean="사정을 감안한다.",
                           form="勘案", written_by="에이전트", created_at=inside),
        "note_example": Example(word=a, sentence="費用を勘案した。", reading="ひようをかんあんした。", korean="비용을 감안했다.",
                                form="勘案", written_by="나", note_order=1, created_at=inside),
        "old_example": Example(word=b, sentence="考慮する。", reading="こうりょする。", korean="고려한다.",
                               form="考慮", written_by="에이전트", created_at=before),
    }
    session.add_all(rows.values())
    session.commit()
    return first, second, rows


def test_lists_only_what_this_import_made(session, client):
    first, second, rows = made(session)
    body = client.get(f"/api/imports/{second.id}/to-confirm").json()
    assert [fix["id"] for fix in body["fixes"]] == [rows["fix"].id]
    # 고칠 후보는 확인 목록과 같은 모양이다(`current`는 그 칸의 지금 값)
    assert body["fixes"][0]["suggestion"] == "헤아림" and body["fixes"][0]["fixable"] is True
    assert body["relations"] == [{
        "id": rows["relation"].id, "a": {"id": rows["relation"].word_a_id, "surface": "勘案", "reading": "かんあん"},
        "b": {"id": rows["relation"].word_b_id, "surface": "考慮", "reading": "こうりょ"},
        "kind": "유의", "note": "둘 다 헤아린다", "confirmed": False,
    }]
    assert [example["id"] for example in body["examples"]] == [rows["example"].id]
    assert body["examples"][0]["word"]["surface"] == "勘案" and body["examples"][0]["confirmed"] is False
    earlier = client.get(f"/api/imports/{first.id}/to-confirm").json()
    assert [fix["id"] for fix in earlier["fixes"]] == [rows["old_fix"].id]
    assert [example["id"] for example in earlier["examples"]] == [rows["old_example"].id]


def test_confirm_keeps_the_row_and_marks_it_edited(session, client):
    _, second, rows = made(session)
    response = client.post(f"/api/relations/{rows['relation'].id}/confirm")
    assert response.status_code == 200 and response.json()["confirmed"] is True
    response = client.post(f"/api/examples/{rows['example'].id}/confirm")
    assert response.status_code == 200 and response.json()["confirmed"] is True
    session.expire_all()
    assert session.get(WordRelation, rows["relation"].id).edited is True
    assert session.get(Example, rows["example"].id).edited is True
    body = client.get(f"/api/imports/{second.id}/to-confirm").json()
    assert [item["confirmed"] for item in body["relations"] + body["examples"]] == [True, True]


def test_delete_removes_it_from_the_list(session, client):
    _, second, rows = made(session)
    relation_id, example_id, second_id = rows["relation"].id, rows["example"].id, second.id
    assert client.delete(f"/api/relations/{relation_id}").status_code == 204
    assert client.delete(f"/api/examples/{example_id}").status_code == 204
    session.expunge_all()
    assert session.get(WordRelation, relation_id) is None
    assert session.get(Example, example_id) is None
    body = client.get(f"/api/imports/{second_id}/to-confirm").json()
    assert body["relations"] == [] and body["examples"] == []
    assert client.delete(f"/api/relations/{relation_id}").status_code == 404


def test_only_the_agents_relations_and_examples(session, client):
    # 내가 만든 관련어와 노트에서 온 예문은 이미 내 것이다. 이 주소로 지우거나 확정하지 않는다
    _, _, rows = made(session)
    assert client.delete(f"/api/relations/{rows['mine'].id}").json()["code"] == "not_found"
    assert client.post(f"/api/examples/{rows['note_example'].id}/confirm").status_code == 404
    assert client.delete(f"/api/examples/{rows['note_example'].id}").status_code == 404
    session.expire_all()
    assert session.get(WordRelation, rows["mine"].id) is not None
    assert session.get(Example, rows["note_example"].id) is not None


def test_running_or_missing_import_is_refused(session, client):
    run = Run(mode="C", report={}, started_at=utc_now())
    session.add(run)
    session.add(Task(kind="word_agent", input={}, origin="넣기", run=run, status="진행 중"))
    session.commit()
    response = client.get(f"/api/imports/{run.id}/to-confirm")
    assert response.status_code == 409 and response.json()["message"] == "넣기가 끝난 뒤에 확정할 수 있습니다"
    assert client.get("/api/imports/999/to-confirm").status_code == 404


def test_stopped_import_is_shown(session, client):
    run = Run(mode="C", report={"error": "넣는 도중 서버가 멈췄습니다"}, started_at=utc_now())
    session.add(run)
    session.commit()
    assert client.get(f"/api/imports/{run.id}/to-confirm").json() == {"fixes": [], "relations": [], "examples": []}


def test_read_only_refuses_confirm_and_delete(session, monkeypatch):
    _, _, rows = made(session)
    monkeypatch.setenv("YOMORI_READ_ONLY", "1")
    with TestClient(create_app(), backend_options=BACKEND_OPTIONS) as client:
        assert client.post(f"/api/relations/{rows['relation'].id}/confirm").status_code == 403
        assert client.delete(f"/api/examples/{rows['example'].id}").status_code == 403
    session.expire_all()
    assert session.get(Example, rows["example"].id) is not None
    assert len(session.scalars(select(WordRelation).where(WordRelation.edited.is_(True))).all()) == 0

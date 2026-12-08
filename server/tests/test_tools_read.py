"""v3: 에이전트가 MCP로 부르는 읽기 도구(`POST /api/tools/{name}`)와 도구 호출 기록."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from test_admin import BACKEND_OPTIONS
from test_import_run import notes, write  # noqa: F401  (fixture)
from yomori.config import get_settings
from yomori.importer.run import run_import
from yomori.main import create_app
from yomori.models import Task, ToolCall, Word
from yomori.tools import TOOL_CALL_LIMIT

CARD = (
    "## 案 생각 안\n0001\n### 음독\n勘案 かんあん 감안, 고려\n案内 あんない 안내\n### 음\nあん\n\n"
    "## 考 생각할 고\n0002\n### 음독\n考慮 こうりょ 고려\n### 음\nこう\n"
)


@pytest.fixture
def setup(session, notes):
    write(notes, "0001.md", CARD)
    run_import(session, get_settings(), mode="A")
    task = session.scalars(select(Task).where(Task.kind == "check_words")).first()
    task.status = "진행 중"
    session.commit()
    words = {word.surface: word for word in session.scalars(select(Word))}
    with TestClient(create_app(), backend_options=BACKEND_OPTIONS) as client:
        yield client, task, words


def call(client, name, **arguments):
    return client.post(f"/api/tools/{name}", json=arguments)


def calls(session):
    session.expire_all()
    return session.scalar(select(func.count()).select_from(ToolCall))


def test_lookup_word_returns_dictionary_rows(setup):
    client, task, words = setup
    response = call(client, "lookup_word", task_id=task.id, surface="勘案")
    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True and body["message"] is None
    first = body["result"]["dictionary"][0]
    assert first["reading"] == "かんあん" and first["pos"] and any("consideration" in en for en in first["en"])
    assert body["result"]["words"] == [{"id": words["勘案"].id, "reading": "かんあん", "glosses": ["감안", "고려"]}]
    nothing = call(client, "lookup_word", task_id=task.id, surface="없는말").json()
    assert nothing["ok"] is True and nothing["result"] == {"dictionary": [], "words": []}


def test_lookup_kanji_has_dictionary_and_card(setup):
    client, task, _ = setup
    body = call(client, "lookup_kanji", task_id=task.id, char="案").json()
    assert body["ok"] is True
    result = body["result"]
    assert set(result) == {"on", "kun", "meaning_en", "korean", "card"}
    assert result["card"]["meaning"] == "생각 안" and {"kind": "음", "reading": "あん"} in result["card"]["readings"]
    refused = call(client, "lookup_kanji", task_id=task.id, char="案内").json()
    assert refused["ok"] is False and "한 글자" in refused["message"]


def test_find_related_returns_candidates(setup):
    client, task, words = setup
    body = call(client, "find_related", task_id=task.id, word_id=words["勘案"].id).json()
    assert body["ok"] is True
    found = {row["id"]: row for row in body["result"]}
    assert found[words["考慮"].id]["why"] == "뜻"
    assert set(found[words["考慮"].id]) == {"id", "surface", "reading", "glosses", "why"}
    missing = call(client, "find_related", task_id=task.id, word_id=99999).json()
    assert missing["ok"] is False and "단어" in missing["message"]


def test_check_example_rejects_sentence_without_word(setup):
    client, task, words = setup
    bad = call(client, "check_example", task_id=task.id, word_id=words["勘案"].id,
               sentence="今日は晴れだ。", reading="きょうははれだ").json()
    assert bad["ok"] is True and bad["result"]["passes"] is False and bad["result"]["reasons"]
    good = call(client, "check_example", task_id=task.id, word_id=words["勘案"].id,
                sentence="状況を勘案して決めた。", reading="じょうきょうをかんあんしてきめた").json()
    assert good["result"] == {"passes": True, "reasons": []}
    wrong = call(client, "check_example", task_id=task.id, word_id=words["勘案"].id,
                 sentence="状況を勘案して決めた。", reading="じょうきょうをかんなんしてきめた").json()
    assert wrong["result"]["passes"] is False


def test_tool_on_finished_task_is_409_and_writes_nothing(setup, session):
    client, task, _ = setup
    task.status = "끝남"
    session.commit()
    response = call(client, "lookup_word", task_id=task.id, surface="勘案")
    assert response.status_code == 409
    assert response.json() == {"ok": False, "result": None, "code": "task_not_active",
                               "message": "진행 중인 작업이 아니다. 지금 상태는 끝남"}
    assert calls(session) == 0
    assert call(client, "lookup_word", task_id=99999, surface="勘案").status_code == 404
    assert call(client, "lookup_word", surface="勘案").status_code == 400
    assert calls(session) == 0


def test_61st_call_is_429_and_fails_task(setup, session):
    client, task, _ = setup
    session.add_all([
        ToolCall(task_id=task.id, tool="lookup_word", arguments={}, ok=True) for _ in range(TOOL_CALL_LIMIT)
    ])
    session.commit()
    response = call(client, "lookup_word", task_id=task.id, surface="勘案")
    assert response.status_code == 429 and response.json()["code"] == "too_many_calls"
    session.expire_all()
    assert task.status == "실패" and task.reason == "도구 호출이 60번을 넘었다"
    assert calls(session) == TOOL_CALL_LIMIT + 1
    assert call(client, "lookup_word", task_id=task.id, surface="勘案").status_code == 409


def test_every_call_is_recorded(setup, session):
    client, task, _ = setup
    call(client, "lookup_word", task_id=task.id, surface="勘案")
    call(client, "lookup_word", task_id=task.id)
    call(client, "check_example", task_id=task.id, word_id="一", sentence="x", reading="x")
    assert call(client, "no_such_tool", task_id=task.id).status_code == 404
    session.expire_all()
    rows = session.scalars(select(ToolCall).order_by(ToolCall.id)).all()
    assert [(row.tool, row.ok) for row in rows] == [
        ("lookup_word", True), ("lookup_word", False), ("check_example", False),
    ]
    assert rows[0].arguments == {"surface": "勘案"} and rows[0].task_id == task.id
    assert "surface" in rows[1].message

"""v3: 넣기와 작업의 방식(v2, A, B)과 도구 호출 기록, 판정의 데이터."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from helpers import BACKEND_OPTIONS
from test_import_run import notes, write  # noqa: F401  (fixture)
from yomori import values
from yomori.config import get_settings
from yomori.importer.run import run_import
from yomori.main import create_app
from yomori.models import Judgment, Run, Task, ToolCall

CARD = "## 明 밝을 명\n0001\n### 음독\n説明 せつめい 설명\n### 훈독\n明かり あかり 불빛\n### 음\nめい\n### 훈\n明かり あかり\n"


def test_agent_modes():
    assert values.AGENT_MODES == ("v2", "A", "B", "C")


def test_import_mode_defaults_to_v2(session, notes):
    write(notes, "0001.md", CARD)
    with TestClient(create_app(), backend_options=BACKEND_OPTIONS) as client:
        response = client.post("/api/imports")
        assert response.status_code == 200
    run = session.get(Run, response.json()["id"])
    assert run.mode == "v2"
    tasks = session.scalars(select(Task)).all()
    assert tasks and {task.mode for task in tasks} == {"v2"}


def test_import_mode_A_is_stored_on_run_and_tasks(session, notes):
    write(notes, "0001.md", CARD)
    write(notes, "어휘/시간.md", "とっくに 벌써\n")
    with TestClient(create_app(), backend_options=BACKEND_OPTIONS) as client:
        response = client.post("/api/imports", json={"mode": "A"})
        assert response.status_code == 200
    run = session.get(Run, response.json()["id"])
    assert run.mode == "A"
    tasks = session.scalars(select(Task)).all()
    assert len({task.kind for task in tasks}) > 1
    assert all(task.mode == "A" for task in tasks)
    assert all(task.prompt_version is None for task in tasks)


def test_import_mode_C_is_stored_and_routes_by_item_kind(session, notes):
    # 노트 폴더 넣기는 형식이 섞여 있다. C는 항목의 종류마다 표를 따른다
    write(notes, "0001.md", CARD)
    write(notes, "어휘/시간.md", "勘案 かんあん 감안\n")
    with TestClient(create_app(), backend_options=BACKEND_OPTIONS) as client:
        response = client.post("/api/imports", json={"mode": "C"})
        assert response.status_code == 200
    run = session.get(Run, response.json()["id"])
    tasks = session.scalars(select(Task)).all()
    assert run.mode == "C" and {task.mode for task in tasks} == {"C"}
    # C는 단어 노트 전용이다. 어휘는 에이전트가, 섞여 온 카드는 v2의 작업이 맡는다
    assert {"word_agent", "kanji_agent", "check_words"} <= {task.kind for task in tasks}
    assert "card_agent" not in {task.kind for task in tasks}
    # 노트 폴더는 형식이 섞여 있어 형식 하나로 정해지는 agent는 받지 않는다
    with TestClient(create_app(), backend_options=BACKEND_OPTIONS) as client:
        response = client.post("/api/imports", json={"mode": "agent"})
        assert response.status_code == 400 and response.json()["code"] == "bad_mode"


def test_import_bad_mode_is_400(session, notes):
    write(notes, "0001.md", CARD)
    with TestClient(create_app(), backend_options=BACKEND_OPTIONS) as client:
        response = client.post("/api/imports", json={"mode": "D"})
        assert response.status_code == 400 and response.json()["code"] == "bad_mode"
        assert client.post("/api/imports", json={"mode": 1}).status_code == 400
    assert session.scalars(select(Run)).first() is None


def test_run_import_takes_mode(session, notes):
    write(notes, "0001.md", CARD)
    run = run_import(session, get_settings(), mode="B")
    assert run.mode == "B"
    assert {task.mode for task in session.scalars(select(Task))} == {"B"}


def test_task_without_run_is_v2(session):
    task = Task(kind="example", input={}, origin="화면 입력")
    session.add(task)
    session.commit()
    assert task.mode == "v2"


def test_tool_call_and_judgment_tables(session):
    run = Run(mode="A")
    task = Task(kind="check_words", input={}, origin="넣기", run=run, prompt_version="A-1")
    session.add_all([run, task])
    session.flush()
    session.add(ToolCall(task_id=task.id, tool="lookup_word", arguments={"surface": "明"}, ok=True))
    session.add(Judgment(run_id=run.id, target="fix", target_id=3, verdict="맞음"))
    session.commit()
    call, = session.scalars(select(ToolCall))
    assert (call.tool, call.arguments, call.ok, call.message) == ("lookup_word", {"surface": "明"}, True, None)
    assert call.created_at is not None and task.mode == "A" and task.prompt_version == "A-1"
    session.add(Judgment(run_id=run.id, target="fix", target_id=3, verdict="틀림"))
    with pytest.raises(IntegrityError):
        session.commit()
    session.rollback()
    session.add(Judgment(run_id=run.id, target="example", target_id=3, verdict="바보"))
    with pytest.raises(IntegrityError):
        session.commit()

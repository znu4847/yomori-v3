"""에이전트 흐름: 독립 리뷰(2026-12-13)가 찾은 문제를 재현한 시험. 고친 뒤의 모양을 단언한다."""
import json
import os
import tempfile
import time

import pytest

from test_agent_queue import client, clock  # noqa: F401
from test_trace import agent, answer, call, fast, flow, now, tool, upload, with_task, SCRIPT  # noqa: F401
from test_worker import hermes, post  # noqa: F401
from yomori import hermes_trace, trace, worker
from yomori.models import Task


def calls_of(body, tool_name):
    return [event for event in body["events"] if event["type"] == "call" and event.get("tool") == tool_name]


def test_call_uploaded_after_server_closed_attempt_is_not_duplicated(client, agent, monkeypatch):
    """도구 호출 한도로 서버가 시도를 닫은 뒤에 작업꾼이 그 호출(Hermes의 기록)을 올린다.
    Hermes는 호출을 state.db에 쓰고 바로 도구를 부르지만 작업꾼은 1초마다 읽어 올리므로, 한도를 넘긴 호출은
    거의 늘 서버가 먼저 받는다. 호출 하나가 흐름에 두 번(서버만의 호출 + '서버에 기록이 없다'는 Hermes의 호출) 나온다."""
    monkeypatch.setattr("yomori.tools.TOOL_CALL_LIMITS", {"card_agent": 1})
    task, (snow, *_) = agent
    upload(client, task, call("m1.0", "call_1", "find_related", task_id=task.id, word_id=snow.id))
    tool(client, task, "find_related", word_id=snow.id)
    upload(client, task, answer("m2", "call_1", "find_related"))
    # 둘째 호출: Hermes가 state.db에 썼으나 작업꾼이 아직 올리지 않았다. 서버가 먼저 받아 한도로 실패시킨다
    assert client.post("/api/tools/find_related", json={"task_id": task.id, "word_id": snow.id}).status_code == 429
    # 작업꾼이 그 호출과 Hermes가 받은 결과를 올린다(시도는 닫혔어도 받는다)
    upload(client, task, call("m3.0", "call_2", "find_related", task_id=task.id, word_id=snow.id),
           answer("m4", "call_2", "find_related", "도구 호출이 1번을 넘었다"))
    body = flow(client, task)
    assert len(calls_of(body, "find_related")) == 2, [
        (event["type"], event.get("call_id"), event.get("message")) for event in body["events"]]
    assert all(event.get("message") != trace.NO_SERVER_RECORD for event in body["events"])


def test_late_calls_with_a_reused_call_id_keep_their_own_lines(client, agent, monkeypatch):
    """공급자가 메시지마다 call_id를 다시 쓴다(c0). 늦게 온 앞 호출이 서버만의 호출에 이어진 뒤에도 같은 id의 다른
    호출(서버에 닿지 않은 것)은 버리지 않고 '서버에 이 호출의 기록이 없다'로 남긴다. 다시 올려도 줄이 늘지 않는다."""
    monkeypatch.setattr("yomori.tools.TOOL_CALL_LIMITS", {"card_agent": 1})
    task, (snow, *_) = agent
    tool(client, task, "find_related", word_id=snow.id)
    assert client.post("/api/tools/find_related", json={"task_id": task.id, "word_id": snow.id}).status_code == 429
    events = [
        call("m1.0", "c0", "find_related", task_id=task.id, word_id=snow.id), answer("m2", "c0", "find_related"),
        call("m3.0", "c0", "find_related", task_id=task.id, word_id=snow.id), answer("m4", "c0", "find_related"),
        # MCP 층이 받지 않아(빠진 인자) 서버에 닿지 않은 호출
        call("m5.0", "c0", "lookup_word", task_id=task.id), answer("m6", "c0", "lookup_word", "인자가 빠졌다"),
    ]
    upload(client, task, *events)
    first = flow(client, task)["events"]
    upload(client, task, *events)
    body = flow(client, task)
    assert body["events"] == first
    assert [event["call_id"] for event in calls_of(body, "find_related")] == ["server-1", "server-2"]
    late = calls_of(body, "lookup_word")
    assert [event["call_id"] for event in late] == ["c0"]
    results = [event for event in body["events"] if event["type"] == "result" and event["seq"] > late[0]["seq"]]
    assert [(event["text"], event["message"]) for event in results] == [("인자가 빠졌다", trace.NO_SERVER_RECORD)]


def test_event_time_out_of_range_is_refused_not_a_server_error(client, agent):
    """밀리초 시각(1.7e12)은 datetime으로 바꾸다 500이 났다. 작업꾼은 5xx이면 다시 올리므로 400으로 받지 않는다."""
    task, _ = agent
    response = upload(client, task, {"key": "m1", "type": "speech", "text": "말", "at": 1.7e12})
    assert response.status_code == 400
    assert upload(client, task, {"key": "m1", "type": "speech", "text": "말", "at": 1.7e9}).status_code == 200


@pytest.mark.parametrize("hermes_arguments, server_arguments", [
    # MCP 층(pydantic)은 모르는 인자를 버리고 넘긴다
    ({"word_id": "SNOW", "why": "같은 주제"}, {"word_id": "SNOW"}),
    # MCP 층은 "true"를 True로 바꿔 넘긴다. str(True)는 "True"라 글로 견주어도 다르다
    ({"word_id": "SNOW", "sentence": "雪が降る。", "reading": "ゆきがふる", "korean": "눈이 온다", "unsure": "true"},
     {"word_id": "SNOW", "sentence": "雪が降る。", "reading": "ゆきがふる", "korean": "눈이 온다", "unsure": True}),
])
def test_arguments_changed_by_mcp_layer_still_link(client, agent, hermes_arguments, server_arguments):
    """Hermes가 적은 인자와 MCP 층이 서버에 넘긴 인자가 다른데 같은 호출이다. 잇지 못하면 Hermes의 호출에는
    '서버에 이 호출의 기록이 없다'(거짓)가, 시도가 닫힐 때 서버만의 호출이 하나 더 붙는다."""
    task, (snow, *_) = agent
    name = "add_example" if "sentence" in hermes_arguments else "find_related"
    fill = lambda args: {key: (snow.id if value == "SNOW" else value) for key, value in args.items()}  # noqa: E731
    upload(client, task, call("m1.0", "call_1", name, task_id=task.id, **fill(hermes_arguments)))
    client.post(f"/api/tools/{name}", json={"task_id": task.id, **fill(server_arguments)})
    upload(client, task, answer("m2", "call_1", name))
    client.post(f"/api/agent/tasks/{task.id}/result", json={"output": {"summary": "끝", "words_checked": 1}, "tokens": 1})
    body = flow(client, task)
    seen = [(event["type"], event.get("call_id"), event.get("message")) for event in body["events"]]
    assert len(calls_of(body, name)) == 1, seen
    assert all(event.get("message") != trace.NO_SERVER_RECORD for event in body["events"]), seen


def test_last_upload_is_sent_again_when_server_is_briefly_unreachable(monkeypatch):
    """Hermes가 끝난 뒤의 마지막 올리기(finish)가 한 번 실패해도(서버 재시작, 5xx) 쉬어 가며 다시 올린다.
    finish 뒤에는 이 시도의 기록을 올릴 때가 없다."""
    monkeypatch.setattr(hermes_trace, "FINISH_WAIT", 0)
    answers = [(200, {}), (0, {}), (200, {})]
    sent = []

    def post(path, body):
        sent.append([event["key"] for event in body["events"]])
        return answers.pop(0)

    run = hermes_trace.Trace(post, 1, 1)
    run.prompt("지시문")
    run.finish("{\"summary\": \"끝\"}")
    # 작업꾼은 여기서 결과를 보낸다. 이 Trace를 다시 쓰는 곳은 없다
    assert ["stdout"] in sent[1:] and sent[-1] == ["stdout"] and len(sent) >= 3, sent


def test_symlinked_temp_dir_still_finds_hermes_session(session, client, post, hermes, agent, fast, tmp_path,
                                                        monkeypatch):
    """작업꾼은 임시 폴더의 이름(`tempfile`)을 알고 Hermes는 `os.getcwd()`(링크를 푼 실제 경로)를 적는다.
    macOS의 임시 폴더(/var/folders/... → /private/var/folders/...)처럼 링크를 지나는 경로여도 세션을 찾는다."""
    real = tmp_path / "real-tmp"
    real.mkdir()
    link = tmp_path / "link-tmp"
    link.symlink_to(real)
    monkeypatch.setattr(tempfile, "tempdir", str(link))
    task, _ = agent
    task = session.get(Task, task.id)
    task.status = "대기"
    session.commit()
    script = tmp_path / "script.json"
    script.write_text(json.dumps(with_task(SCRIPT, task.id)), encoding="utf-8")
    monkeypatch.setenv("FAKE_HERMES_SCRIPT", str(script))
    worker.work(post, hermes, 30, worker.Stop(), until_empty=True, log=lambda line: None, kinds=["card_agent"])
    types = [event["type"] for event in flow(client, task)["events"]]
    assert "call" in types, types


def test_unreadable_row_does_not_lose_the_rows_around_it(tmp_path):
    """한 행을 줄로 바꾸다 오류가 나면(예: 글이 아닌 content) 그 묶음 전체가 버려지고 last_id만 넘어갔다."""
    import sqlite3
    from fake_hermes import SCHEMA
    database = tmp_path / "state.db"
    db = sqlite3.connect(database, isolation_level=None)
    db.executescript(SCHEMA)
    db.execute("INSERT INTO sessions (id, source, cwd, started_at) VALUES ('s', 'oneshot', '/work', 0)")
    for content in ("앞의 말", b"\xea\xb8\x80", "뒤의 말"):
        db.execute("INSERT INTO messages (session_id, role, content, timestamp) VALUES ('s', 'tool', ?, 1)", (content,))
    run = hermes_trace.Trace(lambda path, body: (200, {}), 1, 1)
    run.watch(database, "/work")
    assert [event["text"] for event in run.read(last=True)] == ["앞의 말", "글", "뒤의 말"]

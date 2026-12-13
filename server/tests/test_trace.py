"""v3 에이전트 흐름: 작업 목록(`GET /api/imports/{id}/tasks`)과 작업의 흐름(`GET /api/tasks/{id}/events`).

서버 쪽은 작업꾼이 올리는 기록을 손으로 올려 시험하고, 작업꾼 쪽은 가짜 hermes가 state.db에 쓰는 기록으로 시험한다.
"""
import json
import socket
import sqlite3
import threading
import time
from datetime import datetime, timedelta

import pytest
import uvicorn
from sqlalchemy import select

from test_agent_queue import client, clock  # noqa: F401
from test_worker import hermes, post  # noqa: F401
from yomori import hermes_trace, trace, worker
from yomori.agent import queue
from yomori.main import create_app
from yomori.models import AgentEvent, Kanji, Run, Task, TaskAttempt, ToolCall, Word, WordKanji


@pytest.fixture
def now(clock, monkeypatch):
    # 흐름의 주소도 시험의 시계를 쓴다
    monkeypatch.setattr("yomori.api.trace.utc_now", clock)
    return clock


@pytest.fixture
def agent(session, client, now):
    """B 넣기의 카드 작업 하나를 작업꾼이 받아 간 것."""
    run = Run(mode="B", report={})
    words = [Word(surface=surface, reading=reading, source="책") for surface, reading in (
        ("雪", "ゆき"), ("積雪", "せきせつ"), ("除雪", "じょせつ"))]
    session.add_all([run, *words])
    session.commit()
    task = Task(kind="card_agent", input={"task_id": 0, "kanji": "雪"}, origin="넣기", run=run,
                target={"word": [word.id for word in words], "kanji": ["雪"]})
    session.add(task)
    session.commit()
    task.input = {"task_id": task.id, "kanji": "雪"}
    session.commit()
    assert client.post("/api/agent/tasks/claim", json={"kinds": ["card_agent"]}).json()["task"]["attempt"] == 1
    session.expire_all()
    return task, words


def tool(client, task, name, **arguments):
    return client.post(f"/api/tools/{name}", json={"task_id": task.id, **arguments}).json()


def upload(client, task, *events, attempt=1):
    return client.post(f"/api/agent/tasks/{task.id}/events", json={"attempt": attempt, "events": list(events)})


def flow(client, task, after=0):
    response = client.get(f"/api/tasks/{task.id}/events", params={"after": after})
    assert response.status_code == 200
    return response.json()


def call(key, call_id, name, **arguments):
    return {"key": key, "type": "call", "call_id": call_id, "tool": name, "arguments": arguments, "at": time.time()}


def answer(key, call_id, name, text="Hermes가 받은 글"):
    return {"key": key, "type": "result", "call_id": call_id, "tool": name, "text": text, "at": time.time()}


def lines(body):
    return [(event["type"], event.get("call_id")) for event in body["events"]]


def test_same_tool_many_times_links_each_call_to_its_own_result(session, client, agent):
    task, (snow, *_) = agent
    # 에이전트가 한 메시지에서 find_related를 셋 부른다(둘은 인자가 같다). 서버에는 다른 차례로 닿는다.
    assert upload(client, task, call("m1.0", "call_a", "find_related", task_id=task.id, word_id=snow.id),
                  call("m1.1", "call_b", "find_related", task_id=task.id, word_id=999),
                  call("m1.2", "call_c", "find_related", task_id=task.id, word_id=snow.id)).json() == {"added": 3}
    assert tool(client, task, "find_related", word_id=999)["ok"] is False
    assert tool(client, task, "find_related", word_id=snow.id)["ok"] is True
    assert tool(client, task, "find_related", word_id=snow.id)["ok"] is True
    # Hermes는 결과를 호출의 차례대로 쓴다
    upload(client, task, answer("m2", "call_a", "find_related"), answer("m3", "call_b", "find_related"),
           answer("m4", "call_c", "find_related"))
    body = flow(client, task)
    assert lines(body) == [("call", "call_a"), ("call", "call_b"), ("call", "call_c"),
                           ("result", "call_a"), ("refused", "call_b"), ("result", "call_c")]
    a, b, c = body["events"][3:]
    # 결과의 글은 서버가 돌려준 result다. Hermes가 받은 글(안내문을 두른 것)이 아니다
    assert json.loads(a["text"]) == [] and "message" not in a
    assert b["message"] == "그런 단어가 없다: 999" and "text" not in b
    session.expire_all()
    rows = session.scalars(select(ToolCall).order_by(ToolCall.id)).all()
    assert [(row.arguments["word_id"], row.call_id, row.attempt) for row in rows] == [
        (999, "call_b", 1), (snow.id, "call_a", 1), (snow.id, "call_c", 1)]
    assert rows[1].result == [] and rows[0].result is None


def test_refused_call_does_not_fail_the_task(session, client, agent):
    task, (snow, *_) = agent
    upload(client, task, {"key": "prompt", "type": "prompt", "text": "지시문", "at": time.time()},
           call("m1.0", "call_1", "find_related", task_id=task.id, word_id=999))
    tool(client, task, "find_related", word_id=999)
    upload(client, task, answer("m2", "call_1", "find_related"),
           {"key": "m3", "type": "speech", "text": "없는 단어였다. 다시 찾는다", "at": time.time(), "tokens": 120},
           call("m3.0", "call_2", "find_related", task_id=task.id, word_id=snow.id))
    tool(client, task, "find_related", word_id=snow.id)
    upload(client, task, answer("m4", "call_2", "find_related"),
           {"key": "m5", "type": "final", "text": '{"summary": "끝", "words_checked": 1}', "at": time.time()})
    output = {"summary": "끝", "words_checked": 1}
    assert client.post(f"/api/agent/tasks/{task.id}/result", json={"output": output, "tokens": 900}).status_code == 200
    body = flow(client, task)
    assert [event["type"] for event in body["events"]] == [
        "prompt", "call", "refused", "speech", "call", "result", "final"]
    assert body["task"] == {"id": task.id, "status": "done", "waiting": False, "attempt": 1}
    assert body["events"][3]["tokens"] == 120 and body["events"][0]["tokens"] is None
    session.expire_all()
    assert session.get(Task, task.id).status == "끝남"
    assert session.scalars(select(TaskAttempt)).one().outcome == "끝남"


def test_after_pages_without_gaps_or_repeats(client, agent):
    task, (snow, *_) = agent
    first = [{"key": f"m{n}", "type": "speech", "text": f"말 {n}", "at": time.time()} for n in range(1, 4)]
    assert upload(client, task, *first).json() == {"added": 3}
    body = flow(client, task)
    assert [event["seq"] for event in body["events"]] == [1, 2, 3] and body["next"] == 3
    # 작업꾼이 닿지 않았다고 여겨 같은 것을 다시 올리고, 새 것 하나를 더한다
    assert upload(client, task, *first, {"key": "m4", "type": "speech", "text": "말 4"}).json() == {"added": 1}
    more = flow(client, task, after=body["next"])
    assert [(event["seq"], event["text"]) for event in more["events"]] == [(4, "말 4")] and more["next"] == 4
    assert flow(client, task, after=4) | {"task": None} == {"task": None, "events": [], "next": 4}
    # 처음부터 다시 읽어도 같다(새로고침)
    assert [event["text"] for event in flow(client, task)["events"]] == ["말 1", "말 2", "말 3", "말 4"]


def test_waiting_and_no_record_are_told_apart(session, client, agent, now):
    task, (snow, *_) = agent
    upload(client, task, call("m1.0", "call_1", "find_related", task_id=task.id, word_id=snow.id))
    # 답을 기다리는 중: 작업이 진행 중이고 작업꾼이 방금 기록을 올렸다
    assert flow(client, task)["task"] == {"id": task.id, "status": "running", "waiting": True, "attempt": 1}
    now.forward(seconds=15)
    assert upload(client, task).json() == {"added": 0}  # 올릴 것이 없어도 살아 있다고 알린다
    now.forward(seconds=15)
    assert flow(client, task)["task"]["waiting"] is True
    # 작업꾼이 말이 없다. 작업은 아직 진행 중이지만 답을 기다린다고 하지 않는다
    now.forward(seconds=25)
    assert flow(client, task)["task"] == {"id": task.id, "status": "running", "waiting": False, "attempt": 1}
    # 시도가 실패로 끝났다. 그 호출의 답은 기록에 없다
    reason = "Hermes가 300초 안에 끝나지 않아 멈췄다. 토큰은 어림이다"
    client.post(f"/api/agent/tasks/{task.id}/fail", json={"reason": reason, "tokens": 0, "retry": True})
    body = flow(client, task)
    assert lines(body) == [("call", "call_1"), ("error", None)]
    assert body["events"][1]["message"] == reason and body["task"]["status"] == "queued"
    assert body["task"]["waiting"] is False


def test_closing_attempt_attaches_server_calls_hermes_did_not_report(session, client, agent):
    task, (snow, *_) = agent
    # Hermes의 호출은 올라왔으나 결과는 올라오기 전에 작업꾼이 죽었다. 다른 호출은 Hermes의 기록에 아예 없다
    upload(client, task, call("m1.0", "call_1", "find_related", task_id=task.id, word_id=snow.id))
    tool(client, task, "find_related", word_id=snow.id)
    tool(client, task, "find_related", word_id=999)
    queue.requeue_stale(session, task.claimed_at + queue.CLAIM_TIMEOUT + timedelta(seconds=1))
    session.commit()
    body = flow(client, task)
    assert lines(body) == [("call", "call_1"), ("result", "call_1"), ("call", f"server-{2}"),
                           ("refused", "server-2"), ("error", None)]
    assert body["events"][2]["message"] == trace.NO_HERMES_RECORD
    assert body["events"][4]["message"] == "받아 간 뒤 10분 안에 결과가 오지 않았다"
    # 늦게 온 Hermes의 결과는 이미 답이 있는 호출에 다시 붙지 않는다
    upload(client, task, answer("m2", "call_1", "find_related"))
    assert len(flow(client, task)["events"]) == 5


def test_retry_is_a_new_attempt(session, client, agent):
    task, (snow, *_) = agent
    upload(client, task, {"key": "prompt", "type": "prompt", "text": "첫 시도"})
    tool(client, task, "find_related", word_id=snow.id)
    client.post(f"/api/agent/tasks/{task.id}/fail", json={"reason": "답이 JSON이 아니다", "tokens": 50, "retry": True})
    claimed = client.post("/api/agent/tasks/claim", json={"kinds": ["card_agent"]}).json()["task"]
    assert claimed["attempt"] == 2
    upload(client, task, {"key": "prompt", "type": "prompt", "text": "둘째 시도"}, attempt=2)
    upload(client, task, call("m9.0", "call_1", "find_related", task_id=task.id, word_id=snow.id), attempt=2)
    tool(client, task, "find_related", word_id=snow.id)
    upload(client, task, answer("m10", "call_1", "find_related"), attempt=2)
    body = flow(client, task)
    assert [(event["attempt"], event["type"]) for event in body["events"]] == [
        (1, "prompt"), (1, "call"), (1, "result"), (1, "error"), (2, "prompt"), (2, "call"), (2, "result")]
    assert body["task"]["attempt"] == 2 and body["task"]["status"] == "running"
    session.expire_all()
    assert [row.attempt for row in session.scalars(select(ToolCall).order_by(ToolCall.id))] == [1, 2]
    # 앞 시도의 기록은 늦게 와도 그 시도에 붙는다. 없는 시도는 받지 않는다
    assert upload(client, task, {"key": "late", "type": "speech", "text": "늦은 말"}).json() == {"added": 1}
    assert flow(client, task)["events"][-1]["attempt"] == 1
    assert upload(client, task, attempt=3).status_code == 409


def test_task_list_of_an_import(session, client, agent, now):
    task, words = agent
    other = Task(kind="example", input={}, origin="넣기", run=task.run, target={"word": [words[1].id]})
    kanji = Task(kind="kanji_meaning", input={}, origin="넣기", run=task.run, target={"kanji": ["氷", "霜", "露"]})
    many = Task(kind="relate", input={}, origin="넣기", run=task.run, target={"word": [w.id for w in words[1:]]})
    session.add_all([other, kanji, many])
    session.commit()
    tool(client, task, "find_related", word_id=words[0].id)
    tool(client, task, "find_related", word_id=999)
    now.forward(seconds=12)
    items = client.get(f"/api/imports/{task.run_id}/tasks").json()["items"]
    first = items[0]
    assert first | {"started_at": None} == {
        "id": task.id, "kind": "card_agent", "target": "雪", "status": "running", "calls": 2,
        "tokens": None, "started_at": None, "elapsed_s": 12.0, "usage": None,
    }
    assert first["started_at"].startswith("2026-11-30T10:00:00")
    assert [(item["target"], item["status"], item["calls"], item["tokens"], item["elapsed_s"]) for item in items[1:]] == [
        ("積雪", "queued", 0, None, None), ("氷 外 2", "queued", 0, None, None), ("積雪 外 1", "queued", 0, None, None)]
    kinds = {"input": 1321, "output": 1000, "cache_read": 2000, "cache_write": 0, "reasoning": 400}
    client.post(f"/api/agent/tasks/{task.id}/result", json={
        "output": {"summary": "끝", "words_checked": 3}, "tokens": 4321, "usage": {**kinds, "model": "gpt-5.6-luna"}})
    now.forward(seconds=100)
    first = client.get(f"/api/imports/{task.run_id}/tasks").json()["items"][0]
    assert (first["status"], first["tokens"], first["elapsed_s"]) == ("done", 4321, 12.0)
    # 단가표가 없으면 가격은 None이다
    assert first["usage"] == {"tokens": 4321, **kinds, "estimated": False, "cost_usd": None, "unpriced_tokens": None}


def test_not_found_and_bad_requests(client, agent):
    task, _ = agent
    assert client.get("/api/tasks/999/events").status_code == 404
    assert client.get("/api/tasks/999/events").json()["code"] == "not_found"
    assert client.get("/api/imports/999/tasks").status_code == 404
    assert client.post("/api/agent/tasks/999/events", json={"attempt": 1, "events": []}).status_code == 404
    for bad in (None, {"events": []}, {"attempt": "1", "events": []}, {"attempt": 1, "events": [{"type": "speech"}]},
                {"attempt": 1, "events": [{"key": "k", "type": "refused"}]},
                {"attempt": 1, "events": [{"key": "k", "type": "speech", "tokens": -1}]}):
        assert client.post(f"/api/agent/tasks/{task.id}/events", json=bad).status_code == 400


# 작업꾼 쪽: 가짜 hermes가 프로필의 state.db에 한 건씩 쓰는 기록

SCRIPT = {"foreign": True, "steps": [
    {"say": "카드부터 읽는다", "calls": [{"tool": "read_card", "arguments": {"task_id": 0}}], "tokens": 300, "sleep": 0.3},
    {"calls": [{"tool": "find_related", "arguments": {"task_id": 0, "word_id": 1}},
               {"tool": "find_related", "arguments": {"task_id": 0, "word_id": 2}}], "tokens": 500, "sleep": 0.3},
]}


def with_task(script, task_id):
    text = json.dumps(script).replace('"task_id": 0', f'"task_id": {task_id}')
    return json.loads(text)


@pytest.fixture
def fast(monkeypatch):
    monkeypatch.setattr(hermes_trace, "POLL_SECONDS", 0.05)


def test_worker_uploads_hermes_messages_while_it_runs(session, client, post, hermes, agent, fast, tmp_path, monkeypatch):
    task, _ = agent
    # 받아 간 작업을 되돌리고 작업꾼이 받게 한다
    task = session.get(Task, task.id)
    task.status = "대기"
    session.commit()
    script = tmp_path / "script.json"
    script.write_text(json.dumps(with_task(SCRIPT, task.id)), encoding="utf-8")
    monkeypatch.setenv("FAKE_HERMES_SCRIPT", str(script))
    posted = []

    def spy(path, body):
        posted.append((time.time(), path, [event["type"] for event in body.get("events", [])]))
        return post(path, body)

    done = worker.work(spy, hermes, 30, worker.Stop(), until_empty=True, log=lambda line: None, kinds=["card_agent"])
    assert done == 1
    body = flow(client, task)
    events = body["events"]
    assert [event["type"] for event in events] == [
        "prompt", "speech", "call", "result", "call", "call", "result", "result", "final"]
    assert events[0]["text"].startswith("너는") and f'"task_id":{task.id}' in events[0]["text"]
    assert [event.get("tool") for event in events[1:8]] == [
        None, "read_card", "read_card", "find_related", "find_related", "find_related", "find_related"]
    assert events[4]["arguments"] == {"task_id": task.id, "word_id": 1}
    # 서버에 닿지 않은 가짜 호출이다. Hermes가 받은 글을 안내문을 벗겨 남긴다
    assert events[3]["text"] == '{"ok": true, "result": null, "message": null}'
    assert events[3]["message"] == trace.NO_SERVER_RECORD
    assert json.loads(events[8]["text"]) == {"summary": "雪 카드를 보았다", "words_checked": 0}
    # API 호출마다의 토큰은 그 메시지의 첫 줄에만 있다. 다른 줄은 모른다(null)
    assert [event["tokens"] for event in events] == [None, 300, None, None, 500, None, None, None, 100]
    # 같은 프로필의 다른 세션(다른 폴더)의 기록은 섞이지 않는다
    assert all("다른 일의 비밀" not in json.dumps(event, ensure_ascii=False) for event in events)
    assert body["task"] == {"id": task.id, "status": "done", "waiting": False, "attempt": 2}
    # 도는 동안 한 건씩 올렸다: 결과를 보내기 전에 기록을 여러 번 올렸고, 첫 호출은 마지막 답이 쓰이기 전에 올렸다
    paths = [entry[1] for entry in posted]
    uploads = [entry for entry in posted[:paths.index(f"{task.id}/result")] if entry[1].endswith("/events")]
    assert len(uploads) >= 4
    first_call = next(at for at, _, types in uploads if "call" in types)
    assert first_call < datetime.fromisoformat(events[8]["at"]).timestamp()


def test_worker_without_hermes_usage_leaves_tokens_unknown(session, client, post, hermes, agent, fast, tmp_path, monkeypatch):
    task, _ = agent
    task = session.get(Task, task.id)
    task.status = "대기"
    session.commit()
    script = tmp_path / "script.json"
    script.write_text(json.dumps({**with_task(SCRIPT, task.id), "no_usage": True}), encoding="utf-8")
    monkeypatch.setenv("FAKE_HERMES_SCRIPT", str(script))
    worker.work(post, hermes, 30, worker.Stop(), until_empty=True, log=lambda line: None, kinds=["card_agent"])
    assert {event["tokens"] for event in flow(client, task)["events"]} == {None}


def test_worker_without_hermes_record_still_sends_prompt_and_answer(session, client, post, hermes, now):
    # v2 작업은 기본 프로필로 부르고, 가짜 hermes는 state.db를 쓰지 않는다. 지시문과 Hermes가 낸 답은 남는다
    from test_agent_queue import merge_task, word_with_glosses
    task = merge_task(session, word_with_glosses(session, "내일 아침", "명조"))
    worker.work(post, hermes, 30, worker.Stop(), until_empty=True, log=lambda line: None)
    events = flow(client, task)["events"]
    assert [event["type"] for event in events] == ["prompt", "final"]
    assert set(json.loads(events[1]["text"])) == {"result", "glosses", "note"}


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


@pytest.fixture
def live_server(database, now):
    port = free_port()
    server = uvicorn.Server(uvicorn.Config(create_app(), host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(5)


def test_worker_links_hermes_calls_to_server_calls(session, client, hermes, agent, fast, tmp_path, monkeypatch, live_server):
    # 끝에서 끝까지: 가짜 hermes가 HTTP로 서버의 도구를 부르고, 작업꾼이 HTTP로 기록을 올린다
    task, words = agent
    task = session.get(Task, task.id)
    task.status = "대기"
    session.commit()
    script = {"steps": [
        {"calls": [{"tool": "find_related", "arguments": {"task_id": task.id, "word_id": words[0].id}},
                   {"tool": "find_related", "arguments": {"task_id": task.id, "word_id": 999}}], "sleep": 0.1},
        {"say": "없는 단어는 빼고 다시 본다",
         "calls": [{"tool": "find_related", "arguments": {"task_id": task.id, "word_id": words[1].id}}], "sleep": 0.1},
    ]}
    path = tmp_path / "script.json"
    path.write_text(json.dumps(script), encoding="utf-8")
    monkeypatch.setenv("FAKE_HERMES_SCRIPT", str(path))
    monkeypatch.setenv("YOMORI_SERVER", live_server)
    done = worker.work(worker.http_post(live_server), hermes, 30, worker.Stop(), until_empty=True,
                       log=lambda line: None, kinds=["card_agent"])
    assert done == 1
    events = flow(client, task)["events"]
    assert [(event["type"], event.get("call_id")) for event in events] == [
        ("prompt", None), ("call", "call_1"), ("call", "call_2"), ("result", "call_1"), ("refused", "call_2"),
        ("speech", None), ("call", "call_3"), ("result", "call_3"), ("final", None)]
    assert events[4]["message"] == "그런 단어가 없다: 999"
    session.expire_all()
    assert [(row.call_id, row.ok) for row in session.scalars(select(ToolCall).order_by(ToolCall.id))] == [
        ("call_1", True), ("call_2", False), ("call_3", True)]
    assert session.get(Task, task.id).status == "끝남"
    # 끝난 뒤 다시 읽어도 같은 데이터다
    assert flow(client, task)["events"] == events
    assert session.scalars(select(AgentEvent).where(AgentEvent.task_id == task.id)).all()[-1].seq == len(events)


def test_message_whose_usage_lags_is_held_one_poll(tmp_path):
    # 실호출에서 Hermes가 메시지를 쓴 뒤에 세션의 토큰을 늘린 적이 있다. 한 번 미뤄 그 호출의 토큰을 정확히 얻는다
    from fake_hermes import SCHEMA
    database = tmp_path / "state.db"
    db = sqlite3.connect(database, isolation_level=None)
    db.executescript(SCHEMA)
    db.execute("INSERT INTO sessions (id, source, cwd, started_at) VALUES ('s', 'oneshot', '/work', 0)")
    sent = []
    hermes_run = hermes_trace.Trace(lambda path, body: sent.append(body) or (200, {}), 1, 1)
    hermes_run.watch(database, "/work")

    def message(role, tool_calls=None, content=None):
        db.execute("INSERT INTO messages (session_id, role, content, tool_calls, timestamp) VALUES ('s', ?, ?, ?, 1)",
                   (role, content, json.dumps(tool_calls) if tool_calls else None))

    def usage(tokens):
        db.execute("UPDATE sessions SET api_call_count = api_call_count + 1, input_tokens = input_tokens + ?", (tokens,))

    message("user", content="지시문")
    message("assistant", [{"id": "call_1", "function": {"name": "mcp__yomori_b__read_card", "arguments": "{}"}}])
    assert hermes_run.read(last=False) == []  # 토큰이 아직 없다. 한 번 미룬다
    usage(700)
    assert [(event["type"], event["tokens"]) for event in hermes_run.read(last=False)] == [("call", 700)]
    message("tool", content="결과")
    message("assistant", content='{"summary": "끝"}')
    # 두 번째로 미루지는 않는다: 끝까지 토큰이 오지 않으면 모른다(null)
    assert [(event["type"], event["tokens"]) for event in hermes_run.read(last=False)] == [("result", None)]
    assert [(event["type"], event["tokens"]) for event in hermes_run.read(last=False)] == [("final", None)]


def test_call_that_never_reached_the_server_takes_no_other_record(client, agent):
    task, (snow, *_) = agent
    # MCP 층이 인자가 빠진 call_a를 받지 않아 서버에는 call_b만 닿았다. call_c는 인자의 꼴만 다르다("5"와 5)
    upload(client, task, call("m1.0", "call_a", "find_related", task_id=task.id),
           call("m1.1", "call_b", "find_related", task_id=task.id, word_id=999),
           call("m1.2", "call_c", "find_related", task_id=task.id, word_id=str(snow.id)))
    tool(client, task, "find_related", word_id=999)
    tool(client, task, "find_related", word_id=snow.id)
    upload(client, task, answer("m2", "call_a", "find_related", "Error: word_id is required"),
           answer("m3", "call_b", "find_related"), answer("m4", "call_c", "find_related"))
    a, b, c = flow(client, task)["events"][3:]
    assert (a["type"], a["text"], a["message"]) == ("result", "Error: word_id is required", trace.NO_SERVER_RECORD)
    assert (b["type"], b["message"]) == ("refused", "그런 단어가 없다: 999")
    assert (c["type"], c["call_id"]) == ("result", "call_c") and "message" not in c


def test_reused_call_id_is_answered_per_call(client, agent):
    task, (snow, *_) = agent
    # 공급자가 메시지마다 같은 call_id를 쓴다
    upload(client, task, call("m1.0", "call_0", "find_related", task_id=task.id, word_id=999))
    tool(client, task, "find_related", word_id=999)
    upload(client, task, answer("m2", "call_0", "find_related"),
           call("m3.0", "call_0", "find_related", task_id=task.id, word_id=snow.id))
    tool(client, task, "find_related", word_id=snow.id)
    assert upload(client, task, answer("m4", "call_0", "find_related")).json() == {"added": 1}
    client.post(f"/api/agent/tasks/{task.id}/result", json={"output": {"summary": "끝", "words_checked": 1}, "tokens": 1})
    assert [event["type"] for event in flow(client, task)["events"]] == ["call", "refused", "call", "result"]


def test_estimated_tokens_are_not_shown(client, agent):
    task, _ = agent
    client.post(f"/api/agent/tasks/{task.id}/fail",
                json={"reason": "시간이 다 됐다", "tokens": 4000, "retry": True, "estimated": True})
    client.post("/api/agent/tasks/claim", json={"kinds": ["card_agent"]})
    client.post(f"/api/agent/tasks/{task.id}/result", json={"output": {"summary": "끝", "words_checked": 1}, "tokens": 900})
    item = client.get(f"/api/imports/{task.run_id}/tasks").json()["items"][0]
    # 앞 시도의 토큰은 어림이라 합을 모른다(하루 토큰에는 센다)
    assert (item["status"], item["tokens"]) == ("done", None)
    assert client.get("/api/status").json()["tokens_today"] == 4900


def test_worker_keeps_events_when_server_errs_and_drops_refused_ones():
    answers = [(500, {}), (0, {}), (200, {}), (400, {}), (0, {}), (0, {}), (0, {}), (0, {}), (200, {}),
               (500, {}), (500, {}), (500, {}), (200, {})]
    sent = []

    def post(path, body):
        sent.append([event["key"] for event in body["events"]])
        return answers.pop(0)

    hermes_run = hermes_trace.Trace(post, 1, 1)
    hermes_run.prompt("지시문")      # 500: 남긴다
    hermes_run.flush(force=True)     # 0: 남긴다
    hermes_run.flush(force=True)     # 200: 보냈다
    assert sent == [["prompt"]] * 3 and hermes_run.pending == []
    hermes_run.pending.append({"key": "m1", "type": "speech", "text": "말"})
    hermes_run.flush()               # 400: 받지 않는다. 버린다
    assert hermes_run.pending == []
    hermes_run.pending.append({"key": "m2", "type": "speech", "text": "말"})
    for _ in range(4):               # 서버에 닿지 않는 동안은 몇 번이든 버리지 않는다
        hermes_run.flush(force=True)
    hermes_run.pending.append({"key": "m3", "type": "speech", "text": "말"})
    hermes_run.flush()               # 서버가 돌아왔다. 남긴 것과 새 것을 함께 올린다
    assert sent[-5:] == [["m2"]] * 4 + [["m2", "m3"]] and hermes_run.pending == []
    hermes_run.pending.append({"key": "m4", "type": "speech", "text": "말"})
    for _ in range(3):               # 같은 묶음에 5xx가 세 번 잇달면 버린다(묶음 안의 기록이 오류를 낼 수 있다)
        hermes_run.flush(force=True)
    assert hermes_run.pending == []
    hermes_run.pending.append({"key": "m5", "type": "speech", "text": "말"})
    hermes_run.flush()
    assert sent[-4:] == [["m4"]] * 3 + [["m5"]] and answers == []


def test_broken_hermes_rows_are_skipped_without_losing_others(tmp_path):
    from fake_hermes import SCHEMA
    database = tmp_path / "state.db"
    db = sqlite3.connect(database, isolation_level=None)
    db.executescript(SCHEMA)
    db.execute("INSERT INTO sessions (id, source, cwd, started_at) VALUES ('s', 'oneshot', '/work', 0)")
    calls = json.dumps([1, {"id": "c1", "function": "망가짐"}, {"id": "c2", "function": {"name": "mcp__x__read_card", "arguments": "{}"}}])
    for role, content, tool_calls in (("assistant", None, calls), ("assistant", None, "JSON이 아니다"), ("tool", "결과", None)):
        db.execute("INSERT INTO messages (session_id, role, content, tool_calls, tool_call_id, timestamp)"
                   " VALUES ('s', ?, ?, ?, 'c2', 1)", (role, content, tool_calls))
    hermes_run = hermes_trace.Trace(lambda path, body: (200, {}), 1, 1)
    hermes_run.watch(database, "/work")
    events = hermes_run.read(last=True)
    assert [(event["type"], event.get("call_id"), event.get("tool")) for event in events] == [
        ("call", "c1", None), ("call", "c2", "read_card"), ("result", "c2", None)]


def test_worker_kills_hermes_when_waiting_fails(hermes, tmp_path, monkeypatch, fast):
    import os
    pid_file = tmp_path / "pid"
    monkeypatch.setenv("FAKE_HERMES_PID", str(pid_file))
    monkeypatch.setenv("FAKE_HERMES_SLEEP", "30")

    class Broken(hermes_trace.Trace):
        def poll(self):
            if pid_file.exists():
                raise RuntimeError("서버의 답이 깨졌다")

    with pytest.raises(RuntimeError):
        worker.run_hermes(hermes, "지시문\n입력\n{}", "merge_glosses", 30, trace=Broken(lambda p, b: (200, {}), 1, 1))
    pid = int(pid_file.read_text())
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)


def test_task_claimed_before_the_flow_existed_keeps_its_attempts_apart(session, client, now):
    # 흐름이 생기기 전에 받아 간 작업(시도의 기록이 없다)이 10분 되돌림으로 닫히고, 손으로 attempts를 되돌린 뒤 다시 돈다
    run = Run(mode="B", report={})
    task = Task(kind="card_agent", input={"task_id": 0, "kanji": "雪"}, origin="넣기", run=run,
                status="진행 중", claimed_at=now())
    session.add(task)
    session.commit()
    queue.requeue_stale(session, now() + queue.CLAIM_TIMEOUT + timedelta(seconds=1))
    session.commit()
    task.attempts = 0
    session.commit()
    assert client.post("/api/agent/tasks/claim", json={"kinds": ["card_agent"]}).json()["task"]["attempt"] == 2
    client.post(f"/api/agent/tasks/{task.id}/fail", json={"reason": "다시 안 됐다", "tokens": 0, "retry": True})
    assert [(event["attempt"], event["message"]) for event in flow(client, task)["events"]] == [
        (1, "받아 간 뒤 10분 안에 결과가 오지 않았다"), (2, "다시 안 됐다")]


def test_queued_or_canceled_import_has_no_tasks_yet(session, client):
    # 노트 넣기의 줄에 서서 아직 시작하지 않은 넣기(작업이 없다)와 취소한 넣기는 빈 목록이다
    from yomori import import_queue
    waiting = import_queue.register(session, text="## 雪 눈 설\n", note="雪.md", source="paste", format="kanji_card",
                                    mode="B", words=0, probabilities=None)
    canceled = import_queue.register(session, text="## 氷 얼음 빙\n", note="氷.md", source="paste", format="kanji_card",
                                     mode="B", words=0, probabilities=None)
    assert import_queue.cancel(session, canceled)
    for run in (waiting, canceled):
        response = client.get(f"/api/imports/{run.id}/tasks")
        assert response.status_code == 200 and response.json() == {"items": []}


def test_events_carry_the_model_response_they_belong_to(session, client, agent):
    task, (snow, *_) = agent
    # 응답 하나(m1)가 말과 도구 둘을 내고, 토큰은 그 응답의 첫 줄에만 있다. 결과(m2, m3)는 다른 메시지다
    upload(client, task, {"key": "prompt", "type": "prompt", "text": "지시문", "at": time.time()},
           {"key": "m1", "type": "speech", "text": "카드를 본다", "at": time.time(), "tokens": 500},
           call("m1.0", "call_1", "find_related", task_id=task.id, word_id=snow.id),
           call("m1.1", "call_2", "find_related", task_id=task.id, word_id=999))
    tool(client, task, "find_related", word_id=snow.id)
    tool(client, task, "find_related", word_id=999)
    upload(client, task, answer("m2", "call_1", "find_related"), answer("m3", "call_2", "find_related"),
           {**call("m4.0", "call_3", "find_related", task_id=task.id, word_id=snow.id), "tokens": 700})
    tool(client, task, "find_related", word_id=snow.id)
    upload(client, task, answer("m5", "call_3", "find_related"),
           {"key": "m6", "type": "final", "text": "끝", "at": time.time(), "tokens": 300})
    body = flow(client, task)
    assert [(event["type"], event["response"], event["tokens"]) for event in body["events"]] == [
        ("prompt", None, None), ("speech", 1, 500), ("call", 1, None), ("call", 1, None),
        ("result", 1, None), ("refused", 1, None), ("call", 2, 700), ("result", 2, None), ("final", 3, 300)]
    # 쪽으로 나눠 받아도 번호가 같다
    assert [event["response"] for event in flow(client, task, after=6)["events"]] == [2, 2, 3]
    # 서버만의 호출(Hermes의 기록에 없다)은 응답을 가를 수 없다
    tool(client, task, "find_related", word_id=snow.id)
    queue.requeue_stale(session, task.claimed_at + queue.CLAIM_TIMEOUT + timedelta(seconds=1))
    session.commit()
    assert [(event["type"], event["response"]) for event in flow(client, task, after=9)["events"]] == [
        ("call", None), ("result", None), ("error", None)]


def test_modes_have_screen_names_and_lines(client):
    items = {item["code"]: item for item in client.get("/api/modes").json()["items"]}
    assert {code: item["name"] for code, item in items.items()} == {
        "v2": "워크플로", "A": "워크플로 + 에이전트", "B": "에이전트 주도 · 카드", "C": "에이전트 주도 · 단어",
        "agent": "에이전트 주도", "agent_waiting": "에이전트 주도(형식 대기)"}
    assert {code: item["about"] for code, item in items.items()} == {
        "v2": "코드가 정한 흐름대로 단계마다 프롬프트를 한 번씩 보냅니다. 모델은 도구 없이 답만 냅니다",
        "A": "흐름은 코드가 정하고, 단계마다 에이전트를 부릅니다. 에이전트는 사전과 단어장 도구로 찾아보며 답합니다",
        "B": "책에서 옮긴 한자 카드 한 장을 에이전트 하나가 맡습니다. 차례와 도구는 에이전트가 정합니다",
        "C": "단어장에 없는 한자는 한자마다 에이전트가 도구로 조사하고, 단어는 몇 개씩 묶어 에이전트가 검사, 관련어, 예문을 맡습니다. "
             "차례와 도구는 에이전트가 정합니다",
        "agent": "흐름 없이 에이전트가 노트를 맡아 무엇을 찾고, 무엇을 수정 제안하고, 어떤 도구를 쓸지 스스로 정합니다",
        "agent_waiting": "형식을 고르면 워크플로가 정해집니다",
    }


def test_tool_catalog_gives_each_tool_its_use_and_line(client):
    items = {item["name"]: item for item in client.get("/api/tools").json()["items"]}
    assert items["read_card"] == {"name": "read_card", "use": "보기", "about": "맡은 카드의 한자, 뜻, 적힌 단어를 꺼내 봅니다"}
    assert items["add_example"]["use"] == "쓰기"
    assert {name for name, item in items.items() if item["use"] == "쓰기"} == {
        "propose_fix", "set_reading_type", "add_relation", "add_other", "add_example",
        "propose_example_fix", "set_kanji_meaning", "set_kanji_readings"}
    assert {name for name, item in items.items() if item["use"] == "보기"} == {
        "lookup_word", "lookup_kanji", "kanji_words", "find_related", "check_example", "read_card", "read_words"}
    assert all(item["about"] for item in items.values())


def test_workflow_counts_what_the_agent_did(session, client, agent, now):
    task, (snow, accumulation, removal) = agent
    run = task.run
    run.started_at = now() - timedelta(seconds=1)
    kanji = Kanji(char="雪", meaning="눈 설", status="등록")
    session.add(kanji)
    session.flush()
    session.add_all([WordKanji(word_id=word.id, kanji_id=kanji.id, position=position, card_order=order)
                     for order, (word, position) in enumerate(((snow, 1), (accumulation, 2), (removal, 2)), 1)])
    session.commit()
    work = client.get(f"/api/imports/{run.id}/workflow").json()["work"]
    assert work == {"words_checked": None, "kanji_checked": None, "fixes": 0, "reading_types": 0, "relations": 0, "examples": 0,
                    "calls": 0, "refused": 0, "responses": None}
    upload(client, task, {"key": "m1", "type": "speech", "text": "본다", "at": time.time(), "tokens": 10},
           call("m1.0", "call_1", "read_card"), call("m1.1", "call_2", "set_reading_type"),
           {"key": "m2", "type": "speech", "text": "잇는다", "at": time.time(), "tokens": 20})
    assert tool(client, task, "read_card")["ok"] is True
    assert tool(client, task, "set_reading_type", word_id=accumulation.id, kanji="雪", type="음독")["ok"] is True
    assert tool(client, task, "set_reading_type", word_id=accumulation.id, kanji="雪", type="음독")["ok"] is False
    assert tool(client, task, "add_relation", word_a=accumulation.id, word_b=removal.id, kind="유의", note="")["ok"]
    assert tool(client, task, "propose_fix", word_id=snow.id, field="뜻", suggestion=None, reason="뜻이 비었다")["ok"]
    # 도는 중에도 센다. 마지막 답이 아직 없어 확인한 단어는 모른다
    work = client.get(f"/api/imports/{run.id}/workflow").json()["work"]
    assert work == {"words_checked": None, "kanji_checked": None, "fixes": 1, "reading_types": 1, "relations": 1, "examples": 0,
                    "calls": 5, "refused": 1, "responses": 2}
    client.post(f"/api/agent/tasks/{task.id}/result", json={"output": {"summary": "끝", "words_checked": 3}, "tokens": 30})
    assert client.get(f"/api/imports/{run.id}/workflow").json()["work"]["words_checked"] == 3


def test_response_numbers_continue_across_attempts_and_reused_call_ids(session, client, agent):
    task, (snow, *_) = agent
    upload(client, task, {**call("m1.0", "call_1", "find_related", task_id=task.id, word_id=snow.id), "tokens": 40})
    tool(client, task, "find_related", word_id=snow.id)
    upload(client, task, answer("m2", "call_1", "find_related"))
    client.post(f"/api/agent/tasks/{task.id}/fail", json={"reason": "답이 JSON이 아니다", "tokens": 50, "retry": True})
    assert client.post("/api/agent/tasks/claim", json={"kinds": ["card_agent"]}).json()["task"]["attempt"] == 2
    # 다음 시도의 Hermes는 메시지 id와 call_id를 처음부터 다시 쓴다
    upload(client, task, {**call("m1.0", "call_1", "find_related", task_id=task.id, word_id=snow.id), "tokens": 60},
           attempt=2)
    tool(client, task, "find_related", word_id=snow.id)
    upload(client, task, answer("m2", "call_1", "find_related"), attempt=2)
    body = flow(client, task)
    assert [(event["attempt"], event["type"], event["response"], event["tokens"]) for event in body["events"]] == [
        (1, "call", 1, 40), (1, "result", 1, None), (1, "error", None, None),
        (2, "call", 2, 60), (2, "result", 2, None)]

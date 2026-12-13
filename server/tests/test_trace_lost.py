"""에이전트 흐름: 서버가 몇 초 내려가 있어도 작업꾼이 올리던 흐름의 줄이 빠지지 않는다(독립 리뷰가 찾은 문제)."""

import json
import sqlite3

from yomori.hermes_trace import Trace


def make_state(path, directory):
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE sessions (id TEXT, cwd TEXT, api_call_count INT, input_tokens INT, output_tokens INT,"
               " cache_read_tokens INT, cache_write_tokens INT)")
    db.execute("CREATE TABLE messages (id INTEGER PRIMARY KEY, session_id TEXT, role TEXT, content TEXT,"
               " tool_calls TEXT, tool_call_id TEXT, tool_name TEXT, timestamp REAL)")
    db.execute("INSERT INTO sessions VALUES ('s', ?, 0, 0, 0, 0, 0)", (directory,))
    db.commit()
    return db


def test_events_are_kept_while_the_server_is_down_for_three_polls(tmp_path):
    db = make_state(tmp_path / "state.db", "/tmp/yomori-worker-x")
    sent, down = [], [True]

    def post(path, body):
        if down[0]:
            return 0, {}
        sent.extend(body["events"])
        return 200, {"added": len(body["events"])}

    trace = Trace(post, 1, 1)
    trace.watch(tmp_path / "state.db", "/tmp/yomori-worker-x")
    call = [{"id": "c1", "function": {"name": "mcp__yomori__lookup_word", "arguments": json.dumps({"surface": "明"})}}]
    db.execute("INSERT INTO messages VALUES (1, 's', 'assistant', '찾아본다', ?, NULL, NULL, 1.0)", (json.dumps(call),))
    db.commit()
    trace.poll()   # 서버가 내려가 있다(1)
    trace.poll()   # (2)
    trace.poll()   # (3) 그래도 버리지 않는다
    down[0] = False
    db.execute("INSERT INTO messages VALUES (2, 's', 'tool', '{\"result\": \"...\"}', NULL, 'c1', 'mcp__yomori__lookup_word', 2.0)")
    db.commit()
    trace.finish("끝")
    keys = [event["key"] for event in sent]
    # 말(m1)과 호출(m1.0)도 서버가 돌아온 뒤 함께 올라간다
    assert keys == ["m1", "m1.0", "m2", "stdout"]

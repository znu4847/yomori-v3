"""v3: MCP stdio 서버(`python -m yomori.mcp`). v3 서버의 `/api/tools/*`를 부르는 얇은 층이다."""

import asyncio
import json
import socket
import threading

from yomori import mcp as yomori_mcp
from yomori.mcp.__main__ import build_server

TOOLS = {
    "lookup_word", "lookup_kanji", "find_related", "check_example",
    "read_card", "propose_fix", "set_reading_type", "add_relation", "add_example",
}


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def test_mcp_tool_returns_message_when_server_down(monkeypatch):
    monkeypatch.setenv("YOMORI_SERVER", f"http://127.0.0.1:{free_port()}")
    result = yomori_mcp.call_tool("lookup_word", {"task_id": 1, "surface": "勘案"})
    assert result["ok"] is False and result["message"].startswith("서버에 닿지 않는다")


def test_mcp_server_lists_tools_and_survives_server_down(monkeypatch):
    monkeypatch.setenv("YOMORI_SERVER", f"http://127.0.0.1:{free_port()}")
    server = build_server()
    tools = asyncio.run(server.list_tools())
    assert TOOLS <= {tool.name for tool in tools}
    lookup = next(tool for tool in tools if tool.name == "lookup_word")
    assert set(lookup.input_schema["required"]) == {"task_id", "surface"}
    result = asyncio.run(server.call_tool("check_example", {
        "task_id": 1, "word_id": 2, "sentence": "文", "reading": "ぶん",
    }))
    text = json.loads(result.content[0].text)
    assert text["ok"] is False and text["message"].startswith("서버에 닿지 않는다")


def test_mcp_tool_answers_in_shape_for_bad_address_and_bad_reply(monkeypatch):
    monkeypatch.setenv("YOMORI_SERVER", "어디도 아닌 곳")
    result = yomori_mcp.call_tool("lookup_word", {"task_id": 1, "surface": "勘案"})
    assert result["ok"] is False and result["message"].startswith("서버에 닿지 않는다")

    # HTTP가 아닌 답을 주는 서버. http.client가 BadStatusLine을 낸다.
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)

        def reply():
            connection, _ = listener.accept()
            with connection:
                connection.recv(65536)
                connection.sendall(b"garbage\r\n\r\n")

        thread = threading.Thread(target=reply)
        thread.start()
        monkeypatch.setenv("YOMORI_SERVER", f"http://127.0.0.1:{listener.getsockname()[1]}")
        result = yomori_mcp.call_tool("lookup_word", {"task_id": 1, "surface": "勘案"})
        thread.join(5)
    assert result == {"ok": False, "result": None, "message": result["message"]}
    assert result["message"].startswith("서버에 닿지 않는다")

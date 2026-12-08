"""v3 Task 9: 비교 실험의 도구. 작업꾼의 MCP 서버 고르기, 서버가 빌드한 화면을 주는 것, tools/experiment의 순수한 부분."""
import json
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from test_admin import BACKEND_OPTIONS
from test_mode_a import CHECK_INPUT
from test_worker import hermes  # noqa: F401  (fixture)
from yomori import worker
from yomori.agent.prompts import build_prompt
from yomori.agent.tool_prompts import PROFILE
from yomori.main import create_app

TOOL = Path(__file__).resolve().parents[2] / "tools" / "experiment"


def load_tool():
    loader = SourceFileLoader("experiment_tool", str(TOOL))
    module = module_from_spec(spec_from_loader("experiment_tool", loader))
    loader.exec_module(module)
    return module


# 작업꾼: 어느 프로필과 도구 모음으로 Hermes를 부르나

def test_hermes_tools_for_mcp_kinds_use_the_profile():
    assert worker.hermes_tools("check_words", "A") == (["-p", PROFILE], "mcp-yomori-a")
    # 방식 B의 카드당 에이전트도 MCP 서버를 쓰므로 프로필 yomori로 부른다
    assert worker.hermes_tools("card_agent", "B") == (["-p", PROFILE], "yomori-b")


def test_hermes_tools_profile_provider_uses_the_profile():
    # 로컬 Gemma 공급자는 yomori 프로필에만 있다. 도구를 안 쓰는 v2 작업도 그 프로필로 부른다
    assert worker.hermes_tools("relate", "v2", None, "yomori-gemma") == (["-p", PROFILE], "todo")
    assert worker.hermes_tools("relate", "v2", None, "openai-api") == ([], "todo")


def test_hermes_tools_mcp_server_override_only_for_mcp_kinds():
    # 실험 서버(8752, 8753)를 가리키는 등록을 쓰는 작업꾼
    assert worker.hermes_tools("relate", "A", "yomori-exp-a") == (["-p", PROFILE], "yomori-exp-a")
    assert worker.hermes_tools("card_agent", "B", "yomori-exp-b") == (["-p", PROFILE], "yomori-exp-b")
    # 도구를 쓰지 않는 종류는 v2 그대로다
    assert worker.hermes_tools("check_words", "v2", "yomori-exp-a") == ([], "todo")
    assert worker.hermes_tools("merge_glosses", "A", "yomori-exp-a") == ([], "todo")
    assert worker.hermes_tools("verify_word", "B", "yomori-exp-b") == ([], "web")


def test_run_hermes_reads_the_mcp_server_from_the_environment(hermes, tmp_path, monkeypatch):
    record = tmp_path / "args.json"
    monkeypatch.setenv("FAKE_HERMES_ARGS", str(record))
    monkeypatch.setenv("YOMORI_MCP_SERVER", "yomori-exp-a")
    prompt = build_prompt("check_words", CHECK_INPUT, mode="A", task_id=1)
    run = worker.run_hermes(hermes, prompt, "check_words", 30, mode="A")
    assert run.returncode == 0, run.stderr
    args = json.loads(record.read_text(encoding="utf-8"))
    assert args[:2] == ["-p", PROFILE] and args[args.index("-t") + 1] == "yomori-exp-a"


# 서버가 빌드한 화면을 준다(YOMORI_WEB_DIR)

def test_server_serves_the_built_web_when_asked(session, tmp_path, monkeypatch):
    web = tmp_path / "dist"
    (web / "assets").mkdir(parents=True)
    (web / "index.html").write_text("<!doctype html><title>yomori</title>", encoding="utf-8")
    (web / "assets" / "app.js").write_text("console.log(1)", encoding="utf-8")
    monkeypatch.setenv("YOMORI_WEB_DIR", str(web))
    with TestClient(create_app(), backend_options=BACKEND_OPTIONS) as client:
        assert "<title>yomori</title>" in client.get("/?view=agent").text
        assert client.get("/assets/app.js").text == "console.log(1)"
        # API는 그대로이고 없는 API 주소는 같은 모양의 404다
        assert client.get("/api/experiment/runs").json() == {"runs": []}
        missing = client.get("/api/nothing")
        assert missing.status_code == 404 and missing.json()["code"] == "not_found"


def test_server_without_web_dir_serves_no_page(session, monkeypatch):
    monkeypatch.delenv("YOMORI_WEB_DIR", raising=False)
    with TestClient(create_app(), backend_options=BACKEND_OPTIONS) as client:
        assert client.get("/").status_code == 404


# tools/experiment의 순수한 부분

tool = load_tool()


def test_ports_and_mcp_names_stay_off_the_check_ports():
    assert tool.PORTS == {"v2": 8751, "A": 8752, "B": 8753}
    assert not set(tool.PORTS.values()) & {8731, 8732, 8733}
    assert tool.MCP_SERVERS == {"A": "yomori-exp-a", "B": "yomori-exp-b"}


def test_note_name_takes_only_card_notes():
    import unicodedata
    assert tool.note_name(Path("/x/" + unicodedata.normalize("NFD", "0001~0008 카드.md"))) == "0001~0008 카드.md"
    for bad in ("카드.md", "0001.txt", "_분류.md"):
        with pytest.raises(tool.Failure):
            tool.note_name(Path(bad))


def test_server_and_worker_environments(tmp_path):
    base = {"PATH": "/bin", "YOMORI_DATA_DIR": "/live", "YOMORI_PORT": "8711", "YOMORI_HERMES_BIN": "/opt/hermes"}
    server = tool.server_env(tmp_path, "A", base)
    assert server["PATH"] == "/bin"
    assert server["YOMORI_DATA_DIR"] == str(tmp_path / "exp-A")
    assert server["YOMORI_NOTES_DIR"] == str(tmp_path / "exp-A" / "notes")
    assert (server["YOMORI_HOST"], server["YOMORI_PORT"]) == ("127.0.0.1", "8752")
    assert server["YOMORI_WEB_DIR"].endswith("web/dist")
    assert (server["YOMORI_TOKEN_LIMIT"], server["YOMORI_TOKEN_PAUSE_AT"]) == ("3000000", "1000000")
    assert tool.server_env(tmp_path, "B", base)["YOMORI_TOKEN_PAUSE_AT"] == "2000000"
    worker = tool.worker_env(tmp_path, "B", base)
    assert "YOMORI_DATA_DIR" not in worker
    assert (worker["YOMORI_PORT"], worker["YOMORI_HERMES_TIMEOUT"], worker["YOMORI_MCP_SERVER"]) == ("8753", "599", "yomori-exp-b")
    assert worker["YOMORI_HERMES_BIN"] == "/opt/hermes"
    assert "YOMORI_MCP_SERVER" not in tool.worker_env(tmp_path, "v2", base)


def test_mcp_commands_point_at_the_experiment_ports():
    commands = tool.mcp_commands("/bin/hermes", Path("/venv/bin/python"))
    assert commands == [
        ["/bin/hermes", "-p", "yomori", "mcp", "add", "yomori-exp-a", "--command", "/venv/bin/python",
         "--env", "YOMORI_SERVER=http://127.0.0.1:8752", "--args", "-m", "yomori.mcp"],
        ["/bin/hermes", "-p", "yomori", "mcp", "add", "yomori-exp-b", "--command", "/venv/bin/python",
         "--env", "YOMORI_SERVER=http://127.0.0.1:8753", "--args", "-m", "yomori.mcp"],
    ]


def test_stop_touches_only_the_same_process():
    starts = {10: "500", 11: "999"}
    assert tool.same_process({"pid": 10, "start": "500"}, starts.get)
    # pid가 다른 프로세스에 다시 쓰였다
    assert not tool.same_process({"pid": 11, "start": "500"}, starts.get)
    assert not tool.same_process({"pid": 12, "start": "500"}, starts.get)
    assert not tool.same_process({"pid": 10, "start": None}, starts.get)
    import os
    assert tool.same_process({"pid": os.getpid(), "start": tool.process_start(os.getpid())})


RUN = {"run_id": 1, "mode": "A", "started_at": "x", "finished_at": "y", "active_tasks": 0, "error": None,
       "cards": 20, "tokens": 412345, "seconds": 1830, "tool_calls": 512, "tool_refused": 9, "fixes": 13,
       "examples": 120, "examples_rejected": 7, "relations": 44,
       "judged": {"fix": [9, 13], "relation": [0, 0], "example": [10, 10]}}


def test_report_table_has_numbers_only():
    table = tool.report_table({"v2": None, "A": RUN, "B": {**RUN, "run_id": 2, "finished_at": None, "active_tasks": 3}},
                              "2026-12-09 01:00")
    lines = table.splitlines()
    assert lines[0].startswith("모은 때: 2026-12-09 01:00")
    assert lines[2].startswith("| 방식 | 넣기 | 끝남 | 카드 | 토큰 |")
    assert lines[4].startswith("| v2 | - | 서버에 닿지 않거나 넣기가 없다 |")
    assert lines[5] == ("| A | #1 | 예 | 20 | 412,345 | 30분 30초 | 512 | 9 | 13 | 120 | 7 | 44 "
                        "| 9/13 (69%) | - | 10/10 (100%) |")
    assert "| B | #2 | 아니오(남은 작업 3) |" in lines[6]
    assert all(line.count("|") == lines[2].count("|") for line in lines[2:])


def test_splice_replaces_the_table_and_keeps_the_rest():
    first = tool.splice(tool.DOCUMENT, "표 1")
    assert first.startswith("# v3 비교 실험") and first.endswith(f"{tool.BEGIN}\n표 1\n{tool.END}\n")
    edited = first + "\n## 해석\n\n손으로 쓴 글\n"
    again = tool.splice(edited, "표 2")
    assert "표 1" not in again and f"{tool.BEGIN}\n표 2\n{tool.END}" in again
    assert again.endswith("## 해석\n\n손으로 쓴 글\n")
    assert tool.splice("", "표") == f"{tool.BEGIN}\n표\n{tool.END}\n"


def test_latest_runs_takes_the_newest_and_survives_a_down_server():
    def fetch(mode):
        if mode == "B":
            raise OSError("connection refused")
        return 200, {"runs": [RUN, {**RUN, "run_id": 0}]} if mode == "A" else {"runs": []}
    assert tool.latest_runs(fetch) == {"v2": None, "A": RUN, "B": None}


def test_main_reports_failures_without_a_traceback(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("YOMORI_EXP_ROOT", str(tmp_path))
    note = tmp_path / "0001.md"
    note.write_text("## 明 밝을 명\n", encoding="utf-8")
    assert tool.main(["setup", str(note)]) == 1
    assert "사전이 없다" in capsys.readouterr().err
    assert not (tmp_path / "exp-A").exists()

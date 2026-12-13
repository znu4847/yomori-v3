"""v3 실험실: 넣기마다의 모델, 공급자, 메모. 작업꾼은 모델을 자기 환경이 아니라 받아 간 작업에서 안다."""
import json

from alembic import command
from fastapi.testclient import TestClient
from sqlalchemy import inspect, select

from helpers import BACKEND_OPTIONS
from test_agent_queue import add_task, claim, clock, merge_task, word_with_glosses  # noqa: F401
from test_experiment_api import CARD, upload
from test_experiment_tool import load_tool
from test_import_run import notes, write  # noqa: F401  (fixture)
from test_mode_b import AN, MING
from test_worker import hermes, run_worker  # noqa: F401  (fixture)
from yomori import worker
from yomori.agent import card_agent_prompt, prompts, queue
from yomori.agent.tool_prompts import prompt_version
from yomori.config import get_settings
from yomori.db import utc_now
from yomori.importer.run import run_import
from yomori.main import create_app
from yomori.models import Run, Task

import pytest


@pytest.fixture
def client(session, clock):
    with TestClient(create_app(), backend_options=BACKEND_OPTIONS) as client:
        yield client


@pytest.fixture
def post(client):
    def post(path, body):
        response = client.post(f"/api/agent/tasks/{path}", json=body)
        return response.status_code, response.json()
    return post


# 마이그레이션

def test_migration_adds_and_drops_the_lab_columns(database):
    config, engine = database
    columns = lambda table: {column["name"] for column in inspect(engine).get_columns(table)}  # noqa: E731
    assert {"model", "provider", "memo"} <= columns("run") and "model" in columns("task")
    command.downgrade(config, "0020")
    assert not {"model", "provider", "memo"} & columns("run") and "model" not in columns("task")
    assert "mode" in columns("run")
    command.upgrade(config, "head")
    assert {"model", "provider", "memo"} <= columns("run")


def test_migration_lets_judgments_be_unsure_and_downgrade_drops_them(database):
    from sqlalchemy import text
    config, engine = database
    with engine.begin() as connection:
        connection.execute(text("INSERT INTO run (id, mode, started_at) VALUES (1, 'B', '2026-12-08 00:00:00')"))
        for target_id, verdict in ((1, "맞음"), (2, "애매")):
            connection.execute(text("INSERT INTO judgment (run_id, target, target_id, verdict, created_at) "
                                    "VALUES (1, 'fix', :id, :verdict, '2026-12-08 00:00:00')"),
                               {"id": target_id, "verdict": verdict})
    with pytest.raises(Exception):
        with engine.begin() as connection:
            connection.execute(text("INSERT INTO judgment (run_id, target, target_id, verdict, created_at) "
                                    "VALUES (1, 'fix', 3, '글쎄', '2026-12-08 00:00:00')"))
    command.downgrade(config, "0021")
    with engine.connect() as connection:
        assert connection.execute(text("SELECT verdict FROM judgment")).scalars().all() == ["맞음"]
    with pytest.raises(Exception):
        with engine.begin() as connection:
            connection.execute(text("INSERT INTO judgment (run_id, target, target_id, verdict, created_at) "
                                    "VALUES (1, 'fix', 2, '애매', '2026-12-08 00:00:00')"))
    command.upgrade(config, "head")


# 모델 고르기

def test_override_beats_kind_and_environment(monkeypatch):
    monkeypatch.setenv(prompts.MODEL_ENV, "env/light")
    monkeypatch.setenv(prompts.HEAVY_MODEL_ENV, "env/heavy")
    monkeypatch.setenv(prompts.PROVIDER_ENV, "env-provider")
    assert prompts.model("kanji_readings", "gpt-6-astra") == "gpt-6-astra"
    assert prompts.model("card_agent", "gpt-6-astra") == "gpt-6-astra"
    assert prompts.model("kanji_readings", None) == "env/heavy" and prompts.model("relate", "") == "env/light"
    assert prompts.provider("other") == "other" and prompts.provider(None) == "env-provider"


def test_b_prompt_asks_three_examples_and_its_version_survives_claim(session, notes):
    assert card_agent_prompt.VERSION == "B-2"
    assert "문장을 셋 넣는다" in card_agent_prompt.INSTRUCTION
    assert prompt_version("card_agent", "B") == "B-2"
    write(notes, "0001.md", MING)
    run_import(session, get_settings(), mode="B")
    claimed = queue.claim(session, get_settings(), utc_now(), ["card_agent"])["task"]
    # 받아 갈 때 판을 다시 적어도 v2로 덮지 않는다
    assert session.get(Task, claimed["id"]).prompt_version == "B-2"


# 받아 가기와 결과

def test_claim_carries_the_run_model_and_null_without_one(session, client):
    word = word_with_glosses(session, "내일 아침", "명조")
    run = Run(mode="v2", model="gpt-5.5", provider="openai-api", report={})
    plain = Run(mode="v2", report={})
    session.add_all([run, plain])
    session.commit()
    chosen = merge_task(session, word, run=run)
    default = add_task(session, "kanji_meaning", run=plain, payload={"kanji": []}, target={"kanji": []})
    got = claim(client, kinds=["merge_glosses"])["task"]
    assert (got["id"], got["model"], got["provider"]) == (chosen.id, "gpt-5.5", "openai-api")
    got = claim(client, kinds=["kanji_meaning"])["task"]
    assert (got["id"], got["model"], got["provider"]) == (default.id, None, None)
    session.expire_all()
    assert (chosen.model, default.model) == ("gpt-5.5", None)


def test_result_and_fail_record_the_model_used(session, client):
    word = word_with_glosses(session, "내일 아침", "명조")
    task = merge_task(session, word)
    claim(client)
    assert client.post(f"/api/agent/tasks/{task.id}/fail",
                       json={"reason": "x", "tokens": 1, "retry": True, "model": "gpt-5.6-luna"}).status_code == 200
    session.expire_all()
    assert task.model == "gpt-5.6-luna"
    claim(client)
    assert client.post(f"/api/agent/tasks/{task.id}/result",
                       json={"output": {}, "tokens": 1, "model": 3}).status_code == 400
    output = {"result": "merged", "glosses": ["내일 아침"], "note": ""}
    assert client.post(f"/api/agent/tasks/{task.id}/result",
                       json={"output": output, "tokens": 1, "model": "gpt-5.5"}).status_code == 200
    session.expire_all()
    assert (task.status, task.model) == ("끝남", "gpt-5.5")


def test_one_worker_uses_the_model_of_each_task_not_its_environment(session, client, post, hermes, tmp_path,
                                                                     monkeypatch):
    # 같은 작업꾼이 모델이 다른 두 넣기의 작업을 받는다. 작업꾼의 환경 변수는 넣기의 모델에 진다
    monkeypatch.setenv(prompts.MODEL_ENV, "env/light")
    calls = []
    real = worker.run_hermes

    def spy(hermes_bin, prompt, kind, timeout, mode="v2", model_name=None, provider_name=None, trace=None):
        record = tmp_path / f"args-{len(calls)}.json"
        monkeypatch.setenv("FAKE_HERMES_ARGS", str(record))
        result = real(hermes_bin, prompt, kind, timeout, mode, model_name, provider_name, trace)
        args = json.loads(record.read_text(encoding="utf-8"))
        calls.append((args[args.index("-m") + 1], args[args.index("--provider") + 1]))
        return result

    monkeypatch.setattr(worker, "run_hermes", spy)
    first, second = word_with_glosses(session, "내일 아침", "명조"), word_with_glosses(
        session, "내일 아침", "명조", surface="明日", reading="あす")
    astra = Run(mode="v2", model="gpt-6-astra", provider="other-api", report={})
    plain = Run(mode="v2", report={})
    session.add_all([astra, plain])
    session.commit()
    one, two = merge_task(session, first, run=astra), merge_task(session, second, run=plain)
    done, lines = run_worker(post, hermes)
    assert done == 2
    assert calls == [("gpt-6-astra", "other-api"), ("env/light", "openai-api")]
    assert "gpt-6-astra" in lines[0]
    session.expire_all()
    assert (one.status, one.model, two.status, two.model) == ("끝남", "gpt-6-astra", "끝남", "env/light")


# 올리기와 넣기 목록

def upload_lab(client, name, text, **data):
    return client.post("/api/imports/upload", files={"file": (name, text.encode("utf-8"))}, data=data)


def test_upload_records_model_and_memo_and_runs_list_them(session, notes, client):
    response = upload_lab(client, "0001.md", CARD, mode="B", model=" gpt-5.5 ", memo="  예문  셋 시험 ")
    assert response.status_code == 200
    run = session.get(Run, response.json()["id"])
    assert (run.mode, run.model, run.provider, run.memo) == ("B", "gpt-5.5", None, "예문 셋 시험")
    listed = client.get("/api/experiment/runs").json()["runs"][0]
    assert {key: listed[key] for key in ("mode", "model", "provider", "memo", "prompt_version", "models_used")} == {
        "mode": "B", "model": "gpt-5.5", "provider": None, "memo": "예문 셋 시험", "prompt_version": "B-2",
        "models_used": [],
    }
    claimed = claim(client)["task"]
    assert claimed["kind"] == "card_agent" and claimed["model"] == "gpt-5.5"
    client.post(f"/api/agent/tasks/{claimed['id']}/result",
                json={"output": {"summary": "끝", "words_checked": 2}, "tokens": 5, "model": "gpt-5.5"})
    listed = client.get("/api/experiment/runs").json()["runs"][0]
    assert (listed["prompt_version"], listed["models_used"]) == ("B-2", ["gpt-5.5"])


def test_upload_empty_model_is_the_default(session, notes, client):
    response = upload_lab(client, "0001.md", CARD, mode="A", model="", memo="")
    run = session.get(Run, response.json()["id"])
    assert (run.model, run.provider, run.memo) == (None, None, None)
    assert claim(client)["task"]["model"] is None


@pytest.mark.parametrize("fields", [{"model": "-z"}, {"model": "gpt 5"}, {"provider": "--yolo"},
                                    {"model": "x" * 101}, {"memo": "가" * 201}])
def test_upload_rejects_bad_lab_fields(session, notes, client, fields):
    response = upload_lab(client, "0001.md", CARD, mode="A", **fields)
    assert response.status_code == 400 and response.json()["code"] in {"bad_model", "bad_field"}
    assert list(notes.iterdir()) == [] and session.scalars(select(Run)).first() is None


def test_overlapping_upload_says_which_run_is_still_going(session, notes, client):
    assert upload(client, "0001.md", CARD, "B").status_code == 200
    response = upload(client, "0002.md", CARD.replace("明", "暗"), "A")
    assert response.status_code == 409
    assert "넣기 #1 B가 아직 돌고 있습니다(남은 작업" in response.json()["message"]


def test_one_server_takes_runs_of_every_mode_in_turn(session, notes, client):
    # 서버 하나가 넣기마다 방식을 받는다. 앞 넣기가 끝나면 다음 방식으로 넣는다
    ids = []
    for mode, name, text in (("v2", "0001.md", MING), ("B", "0002.md", AN)):
        response = upload(client, name, text, mode)
        assert response.status_code == 200, response.json()
        ids.append(response.json()["id"])
        while (task := claim(client)["task"]) is not None:
            assert task["mode"] == mode
            client.post(f"/api/agent/tasks/{task['id']}/fail", json={"reason": "시험", "tokens": 0, "retry": False})
    runs = client.get("/api/experiment/runs").json()["runs"]
    assert [(run["run_id"], run["mode"]) for run in runs] == [(ids[1], "B"), (ids[0], "v2")]


# tools/experiment의 실험실

tool = load_tool()


def test_lab_environments_and_mcp_pool(tmp_path):
    base = {"PATH": "/bin", "YOMORI_HERMES_MODEL": "env/light", "YOMORI_HERMES_BIN": "/opt/hermes"}
    hub = tool.lab_server_env(tmp_path, base)
    assert hub["YOMORI_DATA_DIR"] == str(tmp_path / "lab")
    assert (hub["YOMORI_HOST"], hub["YOMORI_PORT"]) == ("127.0.0.1", "8761")
    assert hub["YOMORI_LAB_PEERS_FILE"] == str(tmp_path / "lab" / "peers.json")
    folder = tmp_path / "lab" / "run-3"
    server = tool.run_server_env(folder, 8773, base)
    assert (server["YOMORI_DATA_DIR"], server["YOMORI_PORT"]) == (str(folder), "8773")
    assert server["YOMORI_TOKEN_PAUSE_AT"] == "3000000"
    assert "YOMORI_LAB_PEERS_FILE" not in server
    worker_env = tool.run_worker_env(8773, base)
    # 모델은 넣기가 정한다. 작업꾼의 환경에 남기지 않는다
    assert "YOMORI_HERMES_MODEL" not in worker_env
    assert (worker_env["YOMORI_PORT"], worker_env["YOMORI_MCP_SERVER"]) == ("8773", "yomori-lab-8773")
    assert tool.LAB_PORT not in tool.PORTS.values() and tool.LAB_STATE != tool.STATE
    commands = tool.lab_mcp_commands("/bin/hermes", tool.Path("/venv/bin/python"))
    assert len(commands) == 10
    assert commands[0] == [
        "/bin/hermes", "-p", "yomori", "mcp", "add", "yomori-lab-8771", "--command", "/venv/bin/python",
        "--env", "YOMORI_SERVER=http://127.0.0.1:8771", "--args", "-m", "yomori.mcp"]
    assert commands[-1][5] == "yomori-lab-8780"


def test_free_port_skips_taken_and_open_ports_and_fails_when_full():
    assert tool.free_port(set(), is_open=lambda port: False) == 8771
    assert tool.free_port({8771, 8772}, is_open=lambda port: port == 8773) == 8774
    with pytest.raises(tool.Failure, match="8771~8780을 모두 쓰고 있다"):
        tool.free_port(set(range(8771, 8776)), is_open=lambda port: port >= 8776)


def make_run(root, number, port, mode="B", model=None):
    folder = root / "lab" / f"run-{number}"
    folder.mkdir(parents=True)
    tool.write_meta(folder, {"n": number, "port": port, "mode": mode, "model": model, "memo": None})
    return folder


def test_peers_file_lists_fixed_servers_and_every_run(tmp_path):
    make_run(tmp_path, 1, 8771)
    make_run(tmp_path, 10, 8772, model="gpt-6-luna")
    (tmp_path / "lab" / "run-2").mkdir()  # lab-run.json이 없는 폴더는 넣기가 아니다
    tool.write_peers(tmp_path)
    peers = json.loads((tmp_path / "lab" / "peers.json").read_text(encoding="utf-8"))["peers"]
    assert [(peer["id"], peer["url"]) for peer in peers] == [
        ("exp-v2", "http://127.0.0.1:8751"), ("exp-A", "http://127.0.0.1:8752"), ("exp-B", "http://127.0.0.1:8753"),
        ("hub", "http://127.0.0.1:8761"), ("run-1", "http://127.0.0.1:8771"), ("run-10", "http://127.0.0.1:8772")]
    assert peers[0]["label"] == "실험 #1 v2" and peers[5]["label"] == "실험실 #10"
    # 다음 번호는 lab-run.json이 없는 폴더까지 보고 고른다
    assert tool.next_number(tmp_path) == 11
    from yomori import lab
    assert [peer.id for peer in lab.parse_peers({"peers": peers})] == [peer["id"] for peer in peers]


def test_a_new_run_avoids_ports_of_stopped_runs_then_takes_one_over(tmp_path, monkeypatch):
    # 내려가 있는 넣기의 포트를 새 넣기가 쓰면 둘이 한 서버를 가리킨다. 먼저 피하고, 다 찼을 때만 가져오며 그 넣기의 포트를 비운다
    monkeypatch.setattr(tool, "port_open", lambda port: False)
    make_run(tmp_path, 1, 8771)
    second = make_run(tmp_path, 2, None)
    assert tool.claim_port(tmp_path, second) == 8772
    for number in range(3, 11):
        make_run(tmp_path, number, 8770 + number)
    eleventh = make_run(tmp_path, 11, None)
    assert tool.claim_port(tmp_path, eleventh) == 8771
    assert tool.read_meta(tmp_path / "lab" / "run-1")["port"] is None
    assert tool.read_meta(eleventh)["port"] == 8771
    tool.write_peers(tmp_path)
    peers = json.loads((tmp_path / "lab" / "peers.json").read_text(encoding="utf-8"))["peers"]
    urls = [peer["url"] for peer in peers if peer["id"].startswith("run-")]
    assert "run-1" not in [peer["id"] for peer in peers] and len(urls) == len(set(urls)) == 10


def test_lab_new_checks_fields_before_making_anything(tmp_path):
    with pytest.raises(tool.Failure, match="방식"):
        tool.check_fields("D", None, None)
    with pytest.raises(tool.Failure, match="모델 이름"):
        tool.check_fields("B", "gpt 5", None)
    with pytest.raises(tool.Failure, match="200자"):
        tool.check_fields("B", None, "가" * 201)
    tool.check_fields("A", "gpt-6-luna", "메모")
    tool.check_fields("C", None, None)
    # B는 카드만, C는 단어 노트만 받는다. v2와 A는 가리지 않는다
    tool.check_lab_notes("B", ["카드"])
    tool.check_lab_notes("C", ["어휘", "표현"])
    tool.check_lab_notes("v2", ["카드", "어휘"])
    for mode, kinds in (("B", ["카드", "어휘"]), ("C", ["카드"])):
        with pytest.raises(tool.Failure):
            tool.check_lab_notes(mode, kinds)
    # 단어 노트는 `어휘/`, `표현/` 폴더에 든 .md다. 그 폴더 이름까지 붙여 옮긴다
    assert tool.lab_note(tmp_path / "어휘" / "JLPT N2 01.md") == ("어휘/JLPT N2 01.md", "어휘")
    assert tool.lab_note(tmp_path / "표현" / "문형.md") == ("표현/문형.md", "표현")
    assert tool.lab_note(tmp_path / "0001.md") == ("0001.md", "카드")
    with pytest.raises(tool.Failure):
        tool.lab_note(tmp_path / "메모.md")


LAB_RUN = {"run_id": 2, "mode": "B", "model": None, "provider": None, "models_used": ["gpt-5.6-luna"],
           "prompt_version": "B-2", "memo": "책의 글이 들 수 있는 메모", "started_at": "x", "finished_at": "y",
           "active_tasks": 0, "error": None, "cards": 3, "tokens": 120000, "seconds": 95, "tool_calls": 40,
           "tool_refused": 1, "fixes": 2, "examples": 27, "examples_rejected": 1, "relations": 4,
           "judged": {"fix": [1, 2], "relation": [0, 0], "example": [9, 10]},
           "peer": "run-1", "peer_label": "실험실 #1", "port": 8771}


def test_lab_table_has_server_and_model_and_no_memo():
    body = {
        "peers": [{"id": "exp-B", "label": "실험 #1 B", "port": 8753, "state": "꺼짐"},
                  {"id": "run-1", "label": "실험실 #1", "port": 8771, "state": "켜짐"},
                  {"id": "run-2", "label": "실험실 #2", "port": 8772, "state": "켜짐"}],
        "runs": [{**LAB_RUN, "peer": "run-2", "peer_label": "실험실 #2", "port": 8772, "run_id": 1,
                  "model": "gpt-6-luna", "models_used": ["gpt-6-luna"]}, LAB_RUN],
    }
    lines = tool.lab_table(body, "2026-12-08 19:30").splitlines()
    assert lines[2].startswith("| 서버 | 방식 | 모델 | 프롬프트 버전 |")
    assert lines[4].startswith("| 실험실 #1 · 8771 | B | 기본값(gpt-5.6-luna) | B-2 | 예 | 3 | 120,000 | 1분 35초 |")
    assert lines[5].startswith("| 실험실 #2 · 8772 | B | gpt-6-luna | B-2 |")
    assert lines[-1] == "닿지 않은 서버(꺼짐): 실험 #1 B · 8753. 그 넣기는 이 표에 없다."
    assert "메모" not in "\n".join(lines)
    assert all(line.count("|") == lines[2].count("|") for line in lines[2:6])


def test_lab_table_leaves_out_hidden_servers_and_numbers_only_shared_ones():
    hub = {"peer": "hub", "peer_label": "실험실 허브", "port": 8761}
    body = {
        "peers": [{"id": "hub", "label": "실험실 허브", "port": 8761, "state": "켜짐"},
                  {"id": "run-1", "label": "실험실 #1", "port": 8771, "state": "꺼짐", "hidden": True},
                  {"id": "run-2", "label": "실험실 #2", "port": 8772, "state": "켜짐"}],
        "runs": [{**LAB_RUN, **hub, "run_id": 2}, {**LAB_RUN, **hub, "run_id": 1},
                 {**LAB_RUN, "hidden": True},
                 {**LAB_RUN, "peer": "run-2", "peer_label": "실험실 #2", "port": 8772, "run_id": 1}],
    }
    lines = tool.lab_table(body, "x").splitlines()
    assert [line.split(" | ")[0] for line in lines[4:7]] == [
        "| 실험실 허브 · 8761 · 넣기 #1", "| 실험실 허브 · 8761 · 넣기 #2", "| 실험실 #2 · 8772"]
    assert "실험실 #1" not in "\n".join(lines[:-1])
    assert lines[-1] == "숨긴 서버(확인용으로 몇 장만 돌린 것): 실험실 #1 · 8771. 그 넣기는 이 표에 없다."
    assert not any(line.startswith("닿지 않은") for line in lines)


def test_hide_and_unhide_survive_rewriting_the_peers_file(tmp_path, capsys):
    make_run(tmp_path, 1, 8771)
    make_run(tmp_path, 2, 8772)
    tool.set_hidden(tmp_path, ["run-1", "hub"], hide=True)
    tool.write_peers(tmp_path)  # lab new가 다시 써도 숨김은 hidden.json에 남는다
    peers = json.loads((tmp_path / "lab" / "peers.json").read_text(encoding="utf-8"))["peers"]
    assert [peer["id"] for peer in peers if peer.get("hidden")] == ["hub", "run-1"]
    from yomori import lab
    assert [peer.id for peer in lab.parse_peers({"peers": peers}) if peer.hidden] == ["hub", "run-1"]
    tool.set_hidden(tmp_path, ["hub"], hide=False)
    assert tool.hidden_ids(tmp_path) == {"run-1"}
    assert capsys.readouterr().out.splitlines()[-1] == "숨긴 서버: run-1"
    with pytest.raises(tool.Failure, match="그런 서버가 없다: run-9"):
        tool.set_hidden(tmp_path, ["run-9"], hide=True)
    (tmp_path / "lab" / "hidden.json").write_text("{깨진", encoding="utf-8")
    assert tool.hidden_ids(tmp_path) == set()


def test_rate_shows_unsure_apart_and_reads_old_pairs():
    assert tool.rate([9, 13]) == "9/13 (69%)"
    assert tool.rate([9, 13, 0]) == "9/13 (69%)"
    assert tool.rate([9, 13, 2]) == "9/13 (69%), 애매 2"
    assert tool.rate([0, 0, 3]) == "애매 3"
    assert tool.rate([0, 0]) == "-"


def test_lab_block_is_replaced_in_place():
    first = tool.splice_lab("# 문서\n\n## 뒤\n", "표 1")
    second = tool.splice_lab(first.replace("## 뒤", "## 뒤\n\n덧붙임"), "표 2")
    assert "표 1" not in second and "표 2" in second and "덧붙임" in second
    assert second.count(tool.LAB_BEGIN) == 1


def test_readings_queued_by_a_run_belong_to_that_run(session, notes):
    # 넣기의 kanji_meaning이 이어서 올리는 kanji_readings도 그 넣기의 것이라 넣기의 모델로 돈다
    from test_kanji_readings import tasks as readings_tasks
    from yomori.agent.kinds import HANDLERS
    from yomori.models import Kanji

    run = Run(mode="B", model="gpt-6-astra", report={})
    session.add_all([run, Kanji(char="叩", status="임시")])
    session.commit()
    meaning = Task(kind="kanji_meaning", input={"kanji": [{"char": "叩", "korean": [], "words": []}]},
                   target={"kanji": ["叩"]}, status="진행 중", origin="넣기", run=run)
    session.add(meaning)
    session.commit()
    HANDLERS["kanji_meaning"].apply(session, meaning, {"meanings": [{"char": "叩", "meaning": "뜻", "unsure": False}]})
    session.commit()
    queued, = readings_tasks(session)
    assert (queued.run_id, queued.mode) == (run.id, "B")
    claimed = queue.claim(session, get_settings(), utc_now(), ["kanji_readings"])["task"]
    assert (claimed["id"], claimed["model"]) == (queued.id, "gpt-6-astra")


def test_worker_keeps_going_when_a_run_model_fails(session, client, post, hermes, monkeypatch):
    # 넣기가 정한 모델이 틀리면 Hermes가 0이 아닌 코드로 끝난다. 작업꾼은 내려가지 않고 그 넣기의 작업을 실패로 굳힌다
    monkeypatch.setenv("FAKE_HERMES", "exit")
    word = word_with_glosses(session, "내일 아침", "명조")
    run = Run(mode="v2", model="gpt-5.5x", report={})
    session.add(run)
    session.commit()
    task = merge_task(session, word, run=run)
    done, lines = run_worker(post, hermes)
    assert done == 3 and lines[-1] == "받을 작업이 없다(empty)"
    session.expire_all()
    assert (task.status, task.attempts, task.model) == ("실패", 3, "gpt-5.5x")

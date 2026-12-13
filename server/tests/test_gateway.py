"""관문: 개발용 로그인 두 사용자가 서로의 단어장, 넣기, 흐름에 닿지 못한다. 인스턴스는 실제 서버 프로세스다(127.0.0.1)."""
import base64
import json
import socket
import sqlite3
import time
from datetime import date
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import re

import pytest
from fastapi.testclient import TestClient

from yomori.gateway import policy
from yomori.gateway.app import COOKIE, STATE_COOKIE, Limits, create_gateway, space_script, with_gateway_parts
from yomori.gateway.config import GatewaySettings, from_env
from yomori.gateway.google import LoginFailed, check_claims
from yomori.gateway.instances import Busy, Instance, Instances
from yomori.gateway.store import Full, Store, token_hash

CARD = "## 明 밝을 명\n0001\n### 음독\n説明 せつめい 설명\n### 훈독\n明かり あかり 불빛\n### 음\nめい\n### 훈\n明かり あかり\n"


def free_ports(count: int) -> tuple[int, ...]:
    sockets = []
    try:
        for _ in range(count):
            sock = socket.socket()
            sock.bind(("127.0.0.1", 0))
            sockets.append(sock)
        return tuple(sock.getsockname()[1] for sock in sockets)
    finally:
        for sock in sockets:
            sock.close()


def settings_for(tmp_path: Path, **changes) -> GatewaySettings:
    dictionary = tmp_path / "jmdict.sqlite3"
    if not dictionary.exists():
        sqlite3.connect(dictionary).close()
    # 인스턴스의 HOME을 바꿔 이 기계의 키 파일(판별기)을 읽지 않게 한다. 노트가 밖으로 나가지 않는다
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    values = dict(root=tmp_path / "gw", dictionary=dictionary, dev_login=True, ports=free_ports(3),
                  google_env_file=tmp_path / "none.env", extra_env={"HOME": str(home)},
                  hermes_log=tmp_path / "hermes-agent.log")
    values.update(changes)
    return GatewaySettings(**values)


def login(client: TestClient, name: str) -> dict[str, str]:
    response = client.post("/auth/dev", data={"name": name}, follow_redirects=False)
    assert response.status_code == 303, response.text
    token = response.cookies[COOKIE]
    client.cookies.clear()
    return {"cookie": f"{COOKIE}={token}"}


def database(settings: GatewaySettings, user_id: int) -> Path:
    return settings.users_dir / f"u{user_id}" / "yomori.sqlite3"


def count_runs(settings: GatewaySettings, user_id: int) -> int:
    with sqlite3.connect(database(settings, user_id)) as connection:
        return connection.execute("SELECT COUNT(*) FROM run").fetchone()[0]


def put_card(client: TestClient, who: dict[str, str], mode: str = "A") -> int:
    asked = client.post("/api/imports/note", headers=who, data={"text": CARD, "mode": mode})
    assert asked.status_code == 200, asked.text
    assert asked.json()["status"] == "ask"
    chosen = client.post(f"/api/imports/note/{asked.json()['draft']}/format", headers=who,
                         json={"format": "kanji_card", "mode": mode})
    assert chosen.status_code == 201, chosen.text
    return chosen.json()["id"]


@pytest.fixture
def gateway(tmp_path):
    settings = settings_for(tmp_path)
    # 작업꾼은 이 시험에서 붙이지 않는다(작업꾼 붙이기는 아래의 pump 시험)
    app = create_gateway(settings, pump_seconds=3600)
    with TestClient(app, base_url="http://127.0.0.1:8800") as client:
        yield settings, app, client


def test_two_users_cannot_reach_each_others_vocabulary_imports_or_workflow(gateway):
    settings, app, client = gateway
    alice, bob = login(client, "alice"), login(client, "bob")
    run_id = put_card(client, alice)

    # 넣기는 alice의 단어장에만 있다
    assert [run["id"] for run in client.get("/api/imports", headers=alice).json()["items"]] == [run_id]
    assert client.get("/api/imports", headers=bob).json()["items"] == []
    assert count_runs(settings, 1) == 1 and count_runs(settings, 2) == 0
    # 서로 다른 인스턴스: 다른 포트, 다른 폴더
    instances = app.state.instances.instances
    assert set(instances) == {1, 2} and instances[1].port != instances[2].port
    assert instances[1].folder != instances[2].folder
    # 같은 번호를 bob이 불러도 bob의 단어장에서 찾는다(없다)
    assert client.get(f"/api/imports/{run_id}/workflow", headers=alice).status_code == 200
    assert client.get(f"/api/imports/{run_id}/workflow", headers=bob).status_code == 404
    assert client.post(f"/api/imports/{run_id}/cancel", headers=bob).status_code == 404
    assert count_runs(settings, 1) == 1
    # 노트 파일도 alice의 폴더에만 놓인다
    assert list((settings.users_dir / "u2" / "notes").iterdir()) == []

    # 다시 들어와도 같은 사용자, 같은 단어장
    again = login(client, "alice")
    assert [run["id"] for run in client.get("/api/imports", headers=again).json()["items"]] == [run_id]
    assert len(app.state.store.users()) == 2


def test_without_login_nothing_reaches_an_instance(gateway):
    _settings, app, client = gateway
    assert client.get("/api/status").status_code == 401
    assert client.post("/api/imports/note", data={"text": CARD}).status_code == 401
    page = client.get("/", follow_redirects=False)
    assert page.status_code == 303 and page.headers["location"] == "/login"
    assert client.get("/api/status", headers={"cookie": f"{COOKIE}=forged"}).status_code == 401
    assert app.state.instances.instances == {}


def test_worker_tool_lab_and_model_choosing_paths_are_not_forwarded(gateway):
    _settings, app, client = gateway
    alice = login(client, "alice")
    for method, path in [
        ("POST", "/api/tools/read_card"), ("POST", "/api/tools/propose_fix"),
        ("POST", "/api/agent/tasks/claim"), ("POST", "/api/agent/tasks/1/result"), ("POST", "/api/agent/tasks/1/fail"),
        ("POST", "/api/agent/tasks/1/events"), ("GET", "/api/lab/runs"), ("POST", "/api/lab/1/judgments"),
        ("POST", "/api/imports"), ("POST", "/api/imports/upload"), ("POST", "/api/experiment/judgments"),
        ("POST", "/api/fixes/applied"), ("DELETE", "/api/imports/1"), ("PUT", "/api/kanji/明/confirm"),
        ("POST", "/api/kanji/../tools/read_card"), ("GET", "/api/tools/x"),
    ]:
        response = client.request(method, path, headers=alice)
        assert response.status_code == 403, (method, path, response.status_code)
    assert app.state.instances.instances == {}


def test_cookie_is_not_forwarded_and_writes_need_same_origin(gateway):
    _settings, _app, client = gateway
    alice = login(client, "alice")
    evil = {**alice, "origin": "https://evil.example"}
    assert client.post("/api/imports/note", headers=evil, data={"text": CARD, "mode": "A"}).status_code == 403
    ours = {**alice, "origin": "http://127.0.0.1:8800"}
    assert client.post("/api/imports/note", headers=ours, data={"text": CARD, "mode": "A"}).status_code == 200


def test_mode_b_is_refused_for_users_and_v2_is_the_default(gateway):
    settings, _app, client = gateway
    alice = login(client, "alice")
    # 실습에서 고르는 방식은 셋(명세 "v3 개요" 공개 실습). 에이전트는 서버가 형식을 정한 뒤 B나 C로 바꿔 적는다
    assert settings.allowed_modes == ("v2", "A", "agent")
    assert from_env({}).allowed_modes == ("v2", "A", "agent")
    assert from_env({"YOMORI_GW_MODES": "v2, A"}).allowed_modes == ("v2", "A")
    # 관문은 agent를 통과시킨다(그 뒤는 인스턴스가 정한다). B와 C를 직접 보내는 것은 사용자에게 막는다
    through = client.post("/api/imports/note", headers=alice, data={"text": CARD, "mode": "agent"})
    assert through.status_code != 403 or through.json().get("code") != "mode_not_allowed"
    for direct in ("B", "C"):
        assert client.post("/api/imports/note", headers=alice, data={"text": CARD, "mode": direct}).status_code == 403
        format_answer = client.post("/api/imports/note/1/format", headers=alice, json={"format": "vocab", "mode": direct})
        assert format_answer.json()["code"] == "mode_not_allowed"
    asked = client.post("/api/imports/note", headers=alice, data={"text": CARD})  # 방식을 적지 않으면 v2
    draft = asked.json()["draft"]
    refused = client.post(f"/api/imports/note/{draft}/format", headers=alice, json={"format": "kanji_card", "mode": "B"})
    assert refused.status_code == 403 and refused.json()["code"] == "mode_not_allowed"


def test_budget_and_daily_note_limits(tmp_path):
    settings = settings_for(tmp_path, notes_per_day=1, user_token_budget=1000)
    with TestClient(create_gateway(settings, pump_seconds=3600)) as client:
        alice, bob = login(client, "alice"), login(client, "bob")
        put_card(client, alice)
        second = client.post("/api/imports/note", headers=alice, data={"text": CARD, "mode": "A"})
        assert second.status_code == 429 and second.json()["code"] == "too_many_notes"
        # alice가 예산을 다 쓰면 alice만 막힌다
        put_card(client, bob)
        with sqlite3.connect(database(settings, 2)) as connection:
            connection.execute("INSERT INTO token_use (kind, tokens, used_at) VALUES ('card_agent', 1000, '2026-12-13')")
        assert client.post("/api/imports/note", headers=bob, data={"text": CARD, "mode": "A"}).json()["code"] == "budget"
        assert client.get("/auth/me", headers=bob).json()["tokens_used"] == 1000
        assert client.get("/auth/me", headers=alice).json()["tokens_used"] == 0


def test_total_cap_stops_everyone(tmp_path):
    settings = settings_for(tmp_path, total_token_cap=500)
    with TestClient(create_gateway(settings, pump_seconds=3600)) as client:
        alice, bob = login(client, "alice"), login(client, "bob")
        client.get("/api/status", headers=alice)
        with sqlite3.connect(database(settings, 1)) as connection:
            connection.execute("INSERT INTO token_use (kind, tokens, used_at) VALUES ('card_agent', 500, '2026-12-13')")
        client.app.state.instances._total = (0.0, 0)
        response = client.post("/api/imports/note", headers=bob, data={"text": CARD, "mode": "A"})
        assert response.status_code == 429 and "전체" in response.json()["message"]


def test_dev_login_is_off_in_public_mode_and_google_is_off_without_client(tmp_path):
    settings = settings_for(tmp_path, public_url="https://example.ts.net")
    with TestClient(create_gateway(settings, pump_seconds=3600)) as client:
        assert client.post("/auth/dev", data={"name": "alice"}).status_code == 404
        assert client.get("/auth/google/start", follow_redirects=False).status_code == 404
        assert "로그인을 받지 않습니다" in client.get("/login").text


def test_session_token_is_stored_only_as_hash(gateway):
    settings, app, client = gateway
    alice = login(client, "alice")
    token = alice["cookie"].split("=", 1)[1]
    with sqlite3.connect(settings.database) as connection:
        stored = [row[0] for row in connection.execute("SELECT token_hash FROM session")]
    assert stored == [token_hash(token)] and token not in stored
    logout = client.post("/auth/logout", headers=alice, follow_redirects=False)
    assert logout.status_code == 303
    assert client.get("/api/status", headers=alice).status_code == 401


def test_max_users(tmp_path):
    store = Store(tmp_path / "gw.sqlite3")
    store.user("dev", "a", 1)
    assert store.user("dev", "a", 1).id == 1
    with pytest.raises(Full):
        store.user("dev", "b", 1)


# Google 로그인


def id_token(claims: dict) -> str:
    encode = lambda value: base64.urlsafe_b64encode(json.dumps(value).encode()).rstrip(b"=").decode()
    return f"{encode({'alg': 'RS256'})}.{encode(claims)}.signature"


def google_settings(tmp_path: Path) -> GatewaySettings:
    env = tmp_path / "google-oauth.env"
    env.write_text("GOOGLE_CLIENT_ID=client-1\nGOOGLE_CLIENT_SECRET=secret-1\n")
    env.chmod(0o600)
    return settings_for(tmp_path, public_url="https://example.ts.net", google_env_file=env)


def test_google_login_makes_one_user_per_sub(tmp_path):
    seen = {}

    def exchange(client, code, verifier):
        seen.update(code=code, verifier=verifier, redirect=client.redirect_uri)
        return {"id_token": id_token({"iss": "https://accounts.google.com", "aud": "client-1",
                                      "exp": time.time() + 60, "nonce": seen["nonce"], "sub": "1234",
                                      "email": "someone@example.com"})}

    app = create_gateway(google_settings(tmp_path), google_exchange=exchange, pump_seconds=3600)
    with TestClient(app, base_url="https://example.ts.net") as client:
        start = client.get("/auth/google/start", follow_redirects=False)
        assert start.status_code == 303 and start.headers["location"].startswith("https://accounts.google.com/")
        state = start.cookies[STATE_COOKIE]
        query = parse_qs(urlparse(start.headers["location"]).query)
        seen["nonce"] = query["nonce"][0]
        assert query["redirect_uri"] == ["https://example.ts.net/auth/google/callback"]
        assert query["code_challenge_method"] == ["S256"] and query["scope"] == ["openid email"]
        done = client.get(f"/auth/google/callback?state={state}&code=c1", follow_redirects=False)
        assert done.status_code == 303 and COOKIE in done.cookies
        assert seen["code"] == "c1" and seen["redirect"] == "https://example.ts.net/auth/google/callback"
        users = app.state.store.users()
        assert [(user.provider, user.subject) for user in users] == [("google", "1234")]
        # 이메일은 어디에도 저장하지 않는다
        assert b"someone@example.com" not in (tmp_path / "gw" / "gateway.sqlite3").read_bytes()
        # 같은 state를 다시 쓰지 못한다
        client.cookies.set(STATE_COOKIE, state, path="/auth/google")
        assert client.get(f"/auth/google/callback?state={state}&code=c1").status_code == 400


def test_google_callback_needs_the_state_cookie(tmp_path):
    app = create_gateway(google_settings(tmp_path), google_exchange=lambda *_: {}, pump_seconds=3600)
    with TestClient(app, base_url="https://example.ts.net") as client:
        start = client.get("/auth/google/start", follow_redirects=False)
        state = start.cookies[STATE_COOKIE]
        client.cookies.clear()
        assert client.get(f"/auth/google/callback?state={state}&code=c1").status_code == 400
        assert app.state.store.users() == []


def test_google_client_file_readable_by_others_is_ignored(tmp_path):
    settings = google_settings(tmp_path)
    settings.google_env_file.chmod(0o644)
    with TestClient(create_gateway(settings, pump_seconds=3600)) as client:
        assert client.get("/auth/google/start", follow_redirects=False).status_code == 404


@pytest.mark.parametrize("change, ok", [
    ({}, True),
    ({"iss": "https://evil.example"}, False),
    ({"aud": "other"}, False),
    ({"aud": ["other", "client-1"]}, True),
    ({"exp": 1}, False),
    ({"nonce": "other"}, False),
    ({"sub": ""}, False),
])
def test_id_token_claims(change, ok):
    claims = {"iss": "accounts.google.com", "aud": "client-1", "exp": 2e9, "nonce": "n", "sub": "1", **change}
    if ok:
        check_claims(claims, "client-1", "n", 1e9)
    else:
        with pytest.raises(LoginFailed):
            check_claims(claims, "client-1", "n", 1e9)


# 경로 규칙


@pytest.mark.parametrize("method, path, ok", [
    ("GET", "/", True), ("GET", "/assets/index.js", True), ("GET", "/api/status", True),
    ("GET", "/api/imports/3/workflow", True), ("POST", "/api/imports/note", True),
    ("POST", "/api/imports/note/abc_D-1/format", True), ("POST", "/api/fixes/3/apply", True),
    ("POST", "/api/imports/note/", False), ("POST", "/api/imports//note", False), ("GET", "/api/./tools/x", False),
    ("GET", "/api/lab", False), ("GET", "/api/labs", True), ("POST", "/", False), ("GET", "/a\\b", False),
    # 넣기에서 확정하기: 확정 목록(읽기), 관련어·예문의 맞음과 지우기. 고칠 후보의 맞음과 고침은 전부터 열려 있다
    ("GET", "/api/imports/3/to-confirm", True), ("POST", "/api/fixes/3/confirm", True),
    ("POST", "/api/relations/3/confirm", True), ("POST", "/api/examples/3/confirm", True),
    ("DELETE", "/api/relations/3", True), ("DELETE", "/api/examples/3", True),
    ("DELETE", "/api/relations/3/confirm", False), ("DELETE", "/api/words/3", False), ("DELETE", "/api/fixes/3", False),
    ("DELETE", "/api/relations/x", False), ("POST", "/api/relations/3", False), ("PUT", "/api/examples/3", False),
])
def test_policy(method, path, ok):
    assert policy.allowed(method, path) is ok


# 작업꾼 붙이기와 정리


class FakeProcess:
    count = 0

    def __init__(self, alive=True):
        self.alive = alive
        FakeProcess.count += 1
        self.pid = 4_000_000 + FakeProcess.count

    def poll(self):
        return None if self.alive else 0

    def terminate(self):
        self.alive = False

    def wait(self, _seconds=None):
        return 0


def test_pump_runs_one_worker_at_a_time_in_waiting_order(tmp_path, monkeypatch):
    settings = settings_for(tmp_path, max_workers=1, idle_seconds=100)
    manager = Instances(settings)
    started = []
    monkeypatch.setattr(manager, "start_worker", lambda instance: (started.append(instance.user_id),
                                                                    setattr(instance, "worker", FakeProcess())))
    monkeypatch.setattr(manager, "over_budget", lambda _user: None)
    for user_id in (1, 2):
        manager.instances[user_id] = Instance(user_id, 9000 + user_id, tmp_path, FakeProcess(), last_used=0)
    status = lambda _instance: {"queue_length": 3, "paused": False}
    manager.pump(now=100, status=status)
    assert started == [1]
    manager.pump(now=110, status=status)
    assert started == [1]
    # 1의 작업꾼이 끝나면 기다리던 2가 받는다(1은 쉬는 동안 다시 받지 않는다)
    manager.instances[1].worker.alive = False
    manager.pump(now=120, status=status)
    assert started == [1, 2]


def test_pump_stops_idle_instances_but_not_busy_ones(tmp_path, monkeypatch):
    settings = settings_for(tmp_path, idle_seconds=60)
    manager = Instances(settings)
    monkeypatch.setattr(manager, "over_budget", lambda _user: None)
    idle = Instance(1, 9001, tmp_path, FakeProcess(), last_used=0)
    working = Instance(2, 9002, tmp_path, FakeProcess(), last_used=0, worker=FakeProcess())
    serving = Instance(3, 9003, tmp_path, FakeProcess(), last_used=0, inflight=1)
    manager.instances.update({1: idle, 2: working, 3: serving})
    manager.pump(now=1000, status=lambda _instance: {"queue_length": 0})
    assert set(manager.instances) == {2, 3} and not idle.server.alive


def test_over_budget_user_gets_no_worker(tmp_path, monkeypatch):
    manager = Instances(settings_for(tmp_path))
    monkeypatch.setattr(manager, "over_budget", lambda _user: "user_budget")
    monkeypatch.setattr(manager, "start_worker", lambda _instance: pytest.fail("붙이면 안 된다"))
    manager.instances[1] = Instance(1, 9001, tmp_path, FakeProcess(), last_used=0)
    manager.pump(now=10, status=lambda _instance: {"queue_length": 1})


def test_port_of_a_busy_instance_is_never_handed_to_another_user(tmp_path):
    settings = settings_for(tmp_path, ports=(1,))
    manager = Instances(settings)
    manager.instances[1] = Instance(1, 1, tmp_path, FakeProcess(), last_used=0, inflight=1)
    from yomori.gateway.instances import Busy
    with pytest.raises(Busy):
        with manager.lock:
            manager._claim_port(2)
    manager.instances[1].inflight = 0
    manager.instances[1].worker = FakeProcess()
    with pytest.raises(Busy):
        with manager.lock:
            manager._claim_port(2)
    # 할 일을 기다리는 인스턴스도 내리지 않는다
    manager.instances[1].worker = None
    manager.instances[1].waiting_since = 5.0
    with pytest.raises(Busy):
        with manager.lock:
            manager._claim_port(2)


def test_instance_env_drops_gateway_and_lab_settings(tmp_path, monkeypatch):
    monkeypatch.setenv("YOMORI_LAB_PEERS", "http://127.0.0.1:8790")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "x")
    manager = Instances(settings_for(tmp_path))
    env = manager.server_env(tmp_path, 9001)
    assert "YOMORI_LAB_PEERS" not in env and "GOOGLE_CLIENT_SECRET" not in env
    assert env["YOMORI_HOST"] == "127.0.0.1" and env["YOMORI_PORT"] == "9001"
    instance = Instance(1, 9001, tmp_path, FakeProcess(), last_used=0)
    assert manager.worker_env(instance)["YOMORI_MCP_SERVER"] == "yomori-gw-9001"
    # 스트림 유휴 기준은 관문의 설정이 있을 때만 작업꾼에 넘긴다(없으면 작업꾼의 기본값 120)
    assert "YOMORI_HERMES_STREAM_IDLE" not in manager.worker_env(instance)
    monkeypatch.setenv("YOMORI_HERMES_STREAM_IDLE", "90")
    assert manager.worker_env(instance)["YOMORI_HERMES_STREAM_IDLE"] == "90"
    assert "YOMORI_HERMES_STREAM_IDLE" not in manager.server_env(tmp_path, 9001)
    # 형식 판별의 선(기본 0.8)을 사용자 서버(관리자 것도)에 넘긴다. 비워 두면 넘기지 않는다(늘 묻는다)
    assert manager.server_env(tmp_path, 9001)["YOMORI_FORMAT_THRESHOLD"] == "0.8"
    assert manager.server_env(tmp_path, 9001, admin=True)["YOMORI_FORMAT_THRESHOLD"] == "0.8"
    assert Instances(settings_for(tmp_path, format_threshold=0.9)).server_env(tmp_path, 9001)["YOMORI_FORMAT_THRESHOLD"] == "0.9"
    assert "YOMORI_FORMAT_THRESHOLD" not in Instances(settings_for(tmp_path, format_threshold=None)).server_env(tmp_path, 9001)
    # luna 자리 모델은 관문의 설정이 있을 때만 작업꾼에 넘긴다. terra 자리(HEAVY)는 관문에 있어도 넘기지 않는다
    assert "YOMORI_HERMES_MODEL" not in manager.worker_env(instance)
    monkeypatch.setenv("YOMORI_HERMES_MODEL", "gpt-6-luna")
    monkeypatch.setenv("YOMORI_HERMES_HEAVY_MODEL", "other-terra")
    env = manager.worker_env(instance)
    assert env["YOMORI_HERMES_MODEL"] == "gpt-6-luna" and "YOMORI_HERMES_HEAVY_MODEL" not in env
    assert "YOMORI_HERMES_MODEL" not in manager.server_env(tmp_path, 9001)


def test_instance_server_gets_the_format_threshold_and_price_table(tmp_path, monkeypatch):
    # 관문의 환경에 같은 이름이 있어도 `YOMORI_*`는 빠지고, 관문의 설정에서 온 값만 들어간다
    monkeypatch.setenv("YOMORI_FORMAT_THRESHOLD", "0.3")
    prices = tmp_path / "prices.json"
    manager = Instances(settings_for(tmp_path, prices_file=prices))
    env = manager.server_env(tmp_path, 9001)
    assert env["YOMORI_FORMAT_THRESHOLD"] == "0.8"
    # 단가표 파일이 없으면 넘기지 않는다(서버는 가격 없이 돈다)
    assert "YOMORI_PRICES" not in env
    prices.write_text('{"gpt-5.6-luna": {"input": 1, "output": 2}}', encoding="utf-8")
    assert manager.server_env(tmp_path, 9001)["YOMORI_PRICES"] == str(prices)
    assert manager.server_env(tmp_path, 9001, admin=True)["YOMORI_FORMAT_THRESHOLD"] == "0.8"
    # 관문의 띠도 같은 파일(서버의 모양, 모델이 `models` 밑)을 읽는다. 예전 모양(모델이 맨 위)도 읽는다
    from yomori.gateway.instances import read_prices
    prices.write_text('{"_about": "x", "models": {"gpt-5.6-luna": {"input": 0.2, "cached_input": 0.02, '
                      '"output": 1.2, "free_share": true}}}', encoding="utf-8")
    assert read_prices(prices) == {"gpt-5.6-luna": {"input": 0.2, "cached_input": 0.02, "output": 1.2}}
    prices.write_text('{"gpt-5.6-luna": {"input": 0.2, "output": 1.2}}', encoding="utf-8")
    assert read_prices(prices) == {"gpt-5.6-luna": {"input": 0.2, "output": 1.2}}
    # 기준을 비우면 넘기지 않는다(늘 사람에게 묻는다)
    off = Instances(settings_for(tmp_path, format_threshold=None))
    assert "YOMORI_FORMAT_THRESHOLD" not in off.server_env(tmp_path, 9001)


def test_settings_from_env(tmp_path):
    settings = from_env({"YOMORI_GW_ROOT": str(tmp_path), "YOMORI_GW_PORTS": "8811-8813", "YOMORI_GW_DEV_LOGIN": "1",
                         "YOMORI_GW_PUBLIC_URL": "https://x.ts.net/", "YOMORI_GW_CONFIG": str(tmp_path / "none.env")})
    assert settings.ports == (8811, 8812, 8813) and settings.public_url == "https://x.ts.net"
    assert settings.dev_login and not settings.dev_login_enabled
    assert settings.format_threshold == 0.8 and settings.mcp_wait_seconds == 70
    # 9d6fc16의 이름(YOMORI_GW_MCP_SETTLE)도 받는다. 틀린 기준은 관문이 뜰 때 알린다
    assert from_env({"YOMORI_GW_ROOT": str(tmp_path), "YOMORI_GW_MCP_SETTLE": "75",
                     "YOMORI_GW_CONFIG": str(tmp_path / "none.env")}).mcp_wait_seconds == 75
    with pytest.raises(ValueError):
        from_env({"YOMORI_GW_ROOT": str(tmp_path), "YOMORI_GW_FORMAT_THRESHOLD": "1.5",
                  "YOMORI_GW_CONFIG": str(tmp_path / "none.env")})


def test_daily_note_limit_resets(tmp_path):
    limits = Limits(settings_for(tmp_path, notes_per_day=1))
    assert limits.note(1, date(2026, 12, 13)) and not limits.note(1, date(2026, 12, 13))
    assert limits.note(1, date(2026, 12, 14)) and limits.note(2, date(2026, 12, 13))


# 리뷰에서 나온 것: 포트를 넘기는 때


def test_fence_survives_a_gateway_restart_and_keeps_the_port_for_its_user(tmp_path):
    settings = settings_for(tmp_path, ports=free_ports(1))
    port = settings.ports[0]
    first = Instances(settings)
    worked = Instance(1, port, tmp_path, FakeProcess(), last_used=0)
    first.fence(worked)
    first.store.close()
    # 관문을 다시 띄웠다. 작업꾼(과 Hermes)이 아직 그 포트로 보낼 수 있다
    again = Instances(settings)
    with pytest.raises(Busy):
        with again.lock:
            again._claim_port(2)
    with again.lock:
        assert again._claim_port(1) == port
    # 울타리가 지나면 다른 사용자도 받는다
    again.store.set_lease(port, 1, time.time() - 1)
    again.reserved.clear()
    with again.lock:
        assert again._claim_port(2) == port
    assert again.store.leases()[port][0] == 2


def test_a_user_gets_back_their_own_port_first(tmp_path):
    settings = settings_for(tmp_path, ports=free_ports(3))
    manager = Instances(settings)
    manager.store.set_lease(settings.ports[2], 7, time.time() + 100)
    with manager.lock:
        assert manager._claim_port(7) == settings.ports[2]
        assert manager._claim_port(8) == settings.ports[0]


def test_an_instance_whose_worker_fence_is_up_is_not_evicted(tmp_path):
    settings = settings_for(tmp_path, ports=(1,))
    manager = Instances(settings)
    victim = Instance(1, 1, tmp_path, FakeProcess(), last_used=0)
    manager.instances[1] = victim
    manager.fence(victim)
    with pytest.raises(Busy):
        with manager.lock:
            manager._claim_port(2)
    manager.store.set_lease(1, 1, time.time() - 1)
    with manager.lock:
        assert manager._claim_port(2) == 1
    assert 1 not in manager.instances and not victim.server.alive


def test_pump_does_not_start_a_worker_for_an_instance_dropped_meanwhile(tmp_path, monkeypatch):
    manager = Instances(settings_for(tmp_path, max_workers=2))
    monkeypatch.setattr(manager, "over_budget", lambda _user: None)
    monkeypatch.setattr(manager, "start_worker", lambda _instance: pytest.fail("내린 인스턴스에 붙이면 안 된다"))
    instance = Instance(1, 9001, tmp_path, FakeProcess(), last_used=0)
    manager.instances[1] = instance

    def status(_instance):
        # 상태를 묻는 사이에 그 인스턴스가 내려가고 포트가 다른 사용자에게 갔다
        with manager.lock:
            manager._drop(instance)
            manager.instances[2] = Instance(2, 9001, tmp_path, FakeProcess(), last_used=0)
        return {"queue_length": 1}

    manager.pump(now=100, status=status)


def test_pump_stops_a_worker_whose_server_died_and_keeps_the_port_fenced(tmp_path):
    manager = Instances(settings_for(tmp_path))
    worker = FakeProcess()
    instance = Instance(1, 9001, tmp_path, FakeProcess(alive=False), last_used=0, worker=worker)
    manager.instances[1] = instance
    manager.pump(now=100, status=lambda _i: None, wall=1000.0)
    assert not worker.alive and manager.instances[1] is instance
    assert manager.store.leases()[9001] == (1, 1000.0 + manager.settings.fence_seconds)
    # 작업꾼이 내려가면 인스턴스를 놓지만 울타리는 남는다
    manager.pump(now=110, status=lambda _i: None, wall=1010.0)
    assert 1 not in manager.instances
    assert manager.store.leases()[9001][1] >= 1010.0 + manager.settings.fence_seconds


def test_chunked_body_over_the_limit_is_refused(tmp_path):
    settings = settings_for(tmp_path, max_body_bytes=1000)
    with TestClient(create_gateway(settings, pump_seconds=3600)) as client:
        alice = login(client, "alice")
        body = (b"x" * 100 for _ in range(50))
        response = client.post("/api/imports/note", headers={**alice, "content-type": "text/plain"}, content=body)
        assert response.status_code == 413
        assert client.app.state.instances.instances == {}


def test_dev_sessions_do_not_work_in_public_mode(tmp_path):
    settings = settings_for(tmp_path)
    store = Store(settings.database)
    token = store.open_session(store.user("dev", "alice", 10), 1)
    store.close()
    public = settings_for(tmp_path, public_url="https://example.ts.net")
    with TestClient(create_gateway(public, pump_seconds=3600), base_url="https://example.ts.net") as client:
        assert client.get("/api/status", headers={"cookie": f"{COOKIE}={token}"}).status_code == 401


def test_redirects_from_an_instance_do_not_show_its_address(gateway):
    _settings, _app, client = gateway
    alice = login(client, "alice")
    response = client.get("/api/imports/", headers=alice, follow_redirects=False)
    assert response.status_code in (307, 308)
    assert response.headers["location"] == "/api/imports"


def test_socket_without_public_url_is_refused(tmp_path, monkeypatch):
    from yomori.gateway import __main__ as gateway_main

    monkeypatch.setattr("sys.argv", ["yomori.gateway"])
    monkeypatch.setenv("YOMORI_GW_ROOT", str(tmp_path))
    monkeypatch.setenv("YOMORI_GW_SOCKET", str(tmp_path / "gw.sock"))
    monkeypatch.setenv("YOMORI_GW_DEV_LOGIN", "1")
    monkeypatch.delenv("YOMORI_GW_PUBLIC_URL", raising=False)
    with pytest.raises(SystemExit, match="PUBLIC_URL"):
        gateway_main.main()


def test_non_ascii_state_is_a_failed_login_not_a_crash(tmp_path):
    from yomori.gateway.google import Client, Flow

    flow = Flow(Client("id", "secret", "https://x/auth/google/callback"), lambda *_: {})
    with pytest.raises(LoginFailed):
        flow.finish("상태", "다른", "code")
    assert "secret" not in repr(flow.client)


def test_a_port_being_restarted_for_its_owner_is_not_evicted(tmp_path):
    settings = settings_for(tmp_path, ports=(1,))
    manager = Instances(settings)
    # u1의 서버가 죽어 같은 포트에 다시 띄우는 중이다
    manager.instances[1] = Instance(1, 1, tmp_path, FakeProcess(alive=False), last_used=0, inflight=1)
    manager.reserved.add(1)
    with pytest.raises(Busy):
        with manager.lock:
            manager._claim_port(2)
    manager.instances[1].inflight = 0
    with pytest.raises(Busy):
        with manager.lock:
            manager._claim_port(2)


def test_a_server_is_not_started_on_a_port_someone_already_listens_on(tmp_path):
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        port = listener.getsockname()[1]
        manager = Instances(settings_for(tmp_path, ports=(port,)))
        with pytest.raises(Busy):
            manager._start(1, port)
        assert manager.instances == {}


def test_recover_stops_what_a_crashed_gateway_left_and_fences_its_port(tmp_path):
    import subprocess
    import sys

    from yomori.gateway.instances import proc_start

    manager = Instances(settings_for(tmp_path))
    left = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        manager.store.add_process(left.pid, proc_start(left.pid), 9001, 1, "worker")
        # 번호만 같고 시작 시각이 다른 것(다른 프로세스가 그 번호를 받았다)은 건드리지 않는다
        other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        manager.store.add_process(other.pid, "0", 9002, 2, "worker")
        manager.recover()
        assert left.wait(10) != 0
        assert other.poll() is None
        assert manager.store.leases()[9001][0] == 1 and manager.store.leases()[9001][1] > time.time() + 100
        assert 9002 not in manager.store.leases() and manager.store.processes() == []
    finally:
        for process in (left, other):
            process.kill()
            process.wait()


# 토큰 규칙(명세 "v3 워크플로"의 "토큰"): 하루 몫, 관리자, 모델 고정, 데이터 공유 안내
# 관리자 주소는 가짜다(admin@example.test)


def today() -> str:
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def spend(path: Path, tokens: int, when: str | None = None) -> None:
    with sqlite3.connect(path) as connection:
        connection.execute("INSERT INTO token_use (kind, tokens, used_at) VALUES ('card_agent', ?, ?)",
                           (tokens, when or today()))


def test_login_page_tells_about_openai_data_sharing(gateway):
    _settings, _app, client = gateway
    page = client.get("/login").text
    assert "data-sharing" in page and "OpenAI" in page and "학습" in page
    alice = login(client, "alice")
    assert "OpenAI" in client.get("/auth/me", headers=alice).json()["data_sharing"]


def test_admin_from_settings_is_exempt_and_may_choose_models(tmp_path):
    settings = settings_for(tmp_path, admin_subs=frozenset({"dev:boss"}), notes_per_day=1)
    with TestClient(create_gateway(settings, pump_seconds=3600)) as client:
        boss, alice = login(client, "boss"), login(client, "alice")
        me = client.get("/auth/me", headers=boss).json()
        assert me["admin"] is True and me["subject"] == "dev:boss"
        assert client.get("/auth/me", headers=alice).json()["admin"] is False
        assert "subject" not in client.get("/auth/me", headers=alice).json()
        # 관리자는 v2도, 하루 노트 수를 넘어서도 넣는다
        for _ in range(2):
            assert client.post("/api/imports/note", headers=boss, data={"text": CARD, "mode": "v2"}).status_code == 200
        # 관리자는 실습이 받지 않는 방식(B, C)도 지금처럼 고른다
        for direct in ("B", "C"):
            answer = client.post("/api/imports/note", headers=boss, data={"text": CARD, "mode": direct})
            assert answer.status_code != 403 or answer.json().get("code") != "mode_not_allowed"
        # 모델을 고르는 넣기는 관리자만 관문을 지난다(작업꾼과 도구의 주소는 관리자도 막는다)
        assert client.post("/api/imports", headers=alice, json={"mode": "B", "model": "x"}).status_code == 403
        assert client.post("/api/imports", headers=boss, json={"mode": "B", "model": "x"}).status_code != 403
        assert client.post("/api/tools/read_card", headers=boss).status_code == 403
        # 관리자의 인스턴스에는 모델 허용 목록이 없고, 사용자의 인스턴스에는 있다
        manager = client.app.state.instances
        assert "YOMORI_ALLOWED_MODELS" not in manager.server_env(tmp_path, 1, admin=True)
        assert manager.server_env(tmp_path, 1)["YOMORI_ALLOWED_MODELS"] == "gpt-5.6-terra,gpt-5.6-luna"


def test_admin_flag_is_cleared_when_removed_from_settings(tmp_path):
    settings = settings_for(tmp_path, admin_subs=frozenset({"dev:boss"}))
    with TestClient(create_gateway(settings, pump_seconds=3600)) as client:
        boss = login(client, "boss")
        assert client.get("/auth/me", headers=boss).json()["admin"] is True
    with TestClient(create_gateway(settings_for(tmp_path), pump_seconds=3600)) as client:
        assert client.get("/auth/me", headers=boss).json()["admin"] is False


def test_google_admin_by_verified_email_without_storing_it(tmp_path):
    claims = {"email": "Admin@Example.test", "email_verified": True}

    def exchange(_client, _code, _verifier):
        return {"id_token": id_token({"iss": "accounts.google.com", "aud": "client-1", "exp": time.time() + 60,
                                      "nonce": nonce["value"], "sub": "77", **claims})}

    nonce = {}
    settings = google_settings(tmp_path)
    settings = GatewaySettings(**{**settings.__dict__, "admin_emails": frozenset({"admin@example.test"})})
    app = create_gateway(settings, google_exchange=exchange, pump_seconds=3600)
    with TestClient(app, base_url="https://example.ts.net") as client:
        def sign_in():
            start = client.get("/auth/google/start", follow_redirects=False)
            nonce["value"] = parse_qs(urlparse(start.headers["location"]).query)["nonce"][0]
            return client.get(f"/auth/google/callback?state={start.cookies[STATE_COOKIE]}&code=c",
                              follow_redirects=False)

        assert sign_in().status_code == 303
        assert app.state.store.users()[0].admin is True
        assert b"xample.test" not in settings.database.read_bytes()
        # 확인되지 않은 이메일은 관리자로 보지 않는다
        claims["email_verified"] = False
        sign_in()
        assert app.state.store.users()[0].admin is False


def test_daily_pool_counts_all_users_and_shared_databases_but_not_admins(tmp_path):
    shared = tmp_path / "personal.sqlite3"
    with sqlite3.connect(shared) as connection:
        connection.execute("CREATE TABLE token_use (id INTEGER PRIMARY KEY, task_id INT, kind TEXT, tokens INT, used_at TEXT)")
    settings = settings_for(tmp_path, daily_tokens=1000, users_daily_tokens=600, daily_reserve=50,
                            shared_databases=(shared,))
    with TestClient(create_gateway(settings, pump_seconds=3600)) as client:
        alice, bob = login(client, "alice"), login(client, "bob")
        client.get("/api/status", headers=alice), client.get("/api/status", headers=bob)
        manager = client.app.state.instances
        spend(database(settings, 1), 300)
        spend(database(settings, 1), 900, "2000-01-01 00:00:00")  # 어제 것은 세지 않는다
        state = manager.daily(max_age=0)
        assert (state["users"], state["others"], state["reason"]) == (300, 0, None)
        spend(database(settings, 2), 260)
        assert manager.daily(max_age=0)["reason"] == "users_daily"
        # 관리자의 것은 사용자들의 몫에 들지 않고 전체 몫에만 든다
        assert manager.daily(frozenset({2}), max_age=0)["reason"] is None
        spend(shared, 400)
        state = manager.daily(frozenset({2}), max_age=0)
        assert (state["users"], state["others"], state["reason"]) == (300, 660, "daily")


def test_pump_waits_for_the_reset_and_stops_user_workers_but_not_admins(tmp_path, monkeypatch):
    manager = Instances(settings_for(tmp_path, max_workers=2))
    started = []
    monkeypatch.setattr(manager, "start_worker", lambda instance: (started.append(instance.user_id),
                                                                    setattr(instance, "worker", FakeProcess())))
    monkeypatch.setattr(manager, "over_budget", lambda _user: None)
    reason = {"value": "daily"}
    monkeypatch.setattr(manager, "daily", lambda *_args, **_kw: {"reason": reason["value"]})
    running = FakeProcess()
    manager.instances[1] = Instance(1, 9001, tmp_path, FakeProcess(), last_used=0, worker=running)
    manager.instances[2] = Instance(2, 9002, tmp_path, FakeProcess(), last_used=0)
    manager.instances[3] = Instance(3, 9003, tmp_path, FakeProcess(), last_used=0, admin=True)
    status = lambda _instance: {"queue_length": 2, "paused": False}
    manager.pump(now=100, status=status)
    # 사용자의 작업꾼은 하던 것을 끝내고 내려가고, 기다리는 사용자에게는 붙이지 않는다. 관리자는 돈다
    assert not running.alive and started == [3]
    # 9시(UTC 0시)가 지나 몫이 다시 차면 남은 작업이 이어서 돈다
    reason["value"] = None
    manager.instances[3].worker.alive = False
    manager.pump(now=200, status=status)
    assert started == [3, 1, 2]


def test_settings_file_holds_admins_and_env_wins(tmp_path):
    config = tmp_path / "gateway.env"
    config.write_text("YOMORI_ADMIN_EMAILS=Admin@Example.test, other@example.test\nYOMORI_GW_DAILY_TOKENS=500\n")
    settings = from_env({"YOMORI_GW_CONFIG": str(config), "YOMORI_GW_ROOT": str(tmp_path),
                         "YOMORI_GW_DAILY_TOKENS": "700"})
    assert settings.admin_emails == {"admin@example.test", "other@example.test"}
    assert settings.daily_tokens == 700 and settings.allowed_models == ("gpt-5.6-terra", "gpt-5.6-luna")


@pytest.mark.parametrize("given, kind, expected", [
    # 정한 모델이 없고 기본 모델이 목록 안이면 비워 둔다(작업꾼이 기본 모델로 부르고 실패를 센다)
    (None, "card_agent", None),
    (None, "kanji_readings", None),
    ("gpt-5.6-sol", "card_agent", "gpt-5.6-luna"),
    ("o-paid-model", "kanji_readings", "gpt-5.6-luna"),
    ("gpt-5.6-terra", "example", "gpt-5.6-terra"),
])
def test_server_hands_out_only_allowed_models(given, kind, expected):
    from yomori.api.agent import only_allowed_models

    answer = {"task": {"id": 1, "kind": kind, "model": given, "provider": "yomori-gemma"}}
    allowed = ("gpt-5.6-terra", "gpt-5.6-luna")
    task = only_allowed_models(answer, allowed)["task"]
    assert task["model"] == expected and task["provider"] is None
    # 목록이 없으면(개인용, 관리자) 그대로
    assert only_allowed_models(answer, ()) is answer


def test_allowed_models_setting_from_env(monkeypatch, tmp_path):
    from yomori.config import get_settings

    monkeypatch.setenv("YOMORI_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("YOMORI_ALLOWED_MODELS", "gpt-5.6-terra, gpt-5.6-luna")
    assert get_settings().allowed_models == ("gpt-5.6-terra", "gpt-5.6-luna")
    monkeypatch.delenv("YOMORI_ALLOWED_MODELS")
    assert get_settings().allowed_models == ()


def test_default_model_outside_the_list_is_replaced(monkeypatch):
    from yomori.agent import prompts
    from yomori.api.agent import only_allowed_models

    monkeypatch.setitem(prompts.MODELS, "kanji_readings", "gpt-5.6-sol")
    task = only_allowed_models({"task": {"id": 1, "kind": "kanji_readings", "model": None}},
                               ("gpt-5.6-terra", "gpt-5.6-luna"))["task"]
    assert task["model"] == "gpt-5.6-luna"


def test_empty_model_list_is_refused(tmp_path):
    with pytest.raises(ValueError):
        from_env({"YOMORI_GW_ROOT": str(tmp_path), "YOMORI_GW_MODELS": " ,", "YOMORI_GW_CONFIG": str(tmp_path / "x")})
    manager = Instances(settings_for(tmp_path, allowed_models=()))
    with pytest.raises(ValueError):
        manager.server_env(tmp_path, 1)


def test_admin_emails_are_not_in_repr(tmp_path):
    settings = settings_for(tmp_path, admin_emails=frozenset({"admin@example.test"}))
    assert "example.test" not in repr(settings)


def make_task_table(path: Path, status: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(path) as connection:
        connection.execute("CREATE TABLE IF NOT EXISTS task (id INTEGER PRIMARY KEY, status TEXT)")
        connection.execute("CREATE TABLE IF NOT EXISTS token_use (id INTEGER PRIMARY KEY, task_id INT, kind TEXT, "
                           "tokens INT, used_at TEXT)")
        connection.execute("INSERT INTO task (status) VALUES (?)", (status,))


def test_after_the_reset_queued_work_resumes_without_the_user(tmp_path, monkeypatch):
    settings = settings_for(tmp_path)
    manager = Instances(settings)
    make_task_table(settings.users_dir / "u1" / "yomori.sqlite3", "대기")
    make_task_table(settings.users_dir / "u2" / "yomori.sqlite3", "끝남")
    woken = []
    monkeypatch.setattr(manager, "ensure", lambda user_id, admin=False: (woken.append(user_id),
                                                                        Instance(user_id, 1, tmp_path, FakeProcess(), 0, inflight=1))[1])
    monkeypatch.setattr(manager, "over_budget", lambda _user: None)
    reason = {"value": "daily"}
    monkeypatch.setattr(manager, "daily", lambda *_a, **_k: {"reason": reason["value"], "broken": frozenset()})
    manager.pump(now=100, status=lambda _i: None)
    assert woken == []  # 몫을 기다리는 동안은 깨우지 않는다
    reason["value"] = None
    manager.pump(now=200, status=lambda _i: None)
    assert woken == [1]  # 할 일이 남은 사용자만


def test_one_unreadable_database_stops_only_its_user(tmp_path):
    settings = settings_for(tmp_path, users_daily_tokens=1000, daily_reserve=0)
    manager = Instances(settings)
    make_task_table(settings.users_dir / "u1" / "yomori.sqlite3", "대기")
    (settings.users_dir / "u2").mkdir(parents=True)
    (settings.users_dir / "u2" / "yomori.sqlite3").write_bytes(b"not a database")
    state = manager.daily(max_age=0)
    assert state["reason"] is None and state["broken"] == {2}


def test_an_instance_is_restarted_when_admin_status_changes(tmp_path):
    settings = settings_for(tmp_path, admin_subs=frozenset({"dev:boss"}))
    manager = Instances(settings)
    first = manager.ensure(1, admin=False)
    manager.release(first)
    old = first.server
    second = manager.ensure(1, admin=True)
    try:
        assert second is first and second.admin is True and old.poll() is not None and second.server is not old
        assert second.port == first.port
    finally:
        manager.release(second)
        manager.shutdown()


# 공개 실습의 첫 화면과 단어장 예시


def example_settings(tmp_path: Path, **changes) -> GatewaySettings:
    import subprocess
    import sys

    folder = tmp_path / "demo"
    (folder / "notes").mkdir(parents=True)
    sqlite3.connect(folder / "jmdict.sqlite3").close()
    env = {"PATH": "/usr/bin:/bin", "HOME": str(tmp_path), "YOMORI_DATA_DIR": str(folder)}
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=Path(__file__).resolve().parents[1],
                   env=env, check=True, capture_output=True)
    web = tmp_path / "web"
    web.mkdir()
    (web / "index.html").write_text("<!doctype html><html><body><div id='root'></div></body></html>")
    port = free_ports(1)[0]
    return settings_for(tmp_path, example_dir=folder, example_port=port, web_dir=web,
                        public_url="https://example.ts.net", **changes)


def test_first_visit_goes_straight_to_the_demo_and_start_is_not_ready_yet(tmp_path):
    settings = example_settings(tmp_path)
    with TestClient(create_gateway(settings, pump_seconds=3600), base_url="https://example.ts.net") as client:
        # 따로 된 첫 화면은 없다. 처음 온 사람은 데모(읽기 전용)로 바로 들어간다
        page = client.get("/")
        assert page.status_code == 200 and "window.yomoriSpace=\"demo\"" in page.text
        assert client.get("/api/status").json()["read_only"] is True
        for old in ("/choose", "/welcome", "/continue"):
            moved = client.get(old, follow_redirects=False)
            assert moved.status_code == 303 and moved.headers["location"] == "/"
        # 앱의 메뉴가 쓰는 것: 지금 쪽과 내 단어장이 있는지
        assert client.get("/gw/space").json() == {"space": "demo", "has_mine": False, "start": False}
        assert client.post("/start", headers=PUBLIC).status_code == 404
        # 내 단어장이 없으면 그쪽으로 바꿀 수 없다
        assert client.post("/gw/space", headers=PUBLIC, json={"space": "mine"}).status_code == 409


def test_demo_is_read_only_and_marked_for_the_app(tmp_path):
    settings = example_settings(tmp_path)
    with TestClient(create_gateway(settings, pump_seconds=3600), base_url="https://example.ts.net") as client:
        chosen = client.get("/example", follow_redirects=False)
        assert chosen.status_code == 303 and chosen.headers["location"] == "/"
        cookie = chosen.headers["set-cookie"]
        assert "yomori_view=example" in cookie and "HttpOnly" in cookie and "Secure" in cookie
        assert client.get("/api/status").json()["read_only"] is True
        page = client.get("/").text
        # 앱이 쪽을 알고(화면 기억을 따로 둔다), 맨 위 띠가 붙는다. 처음 화면으로 가는 고리는 없다
        assert "window.yomoriSpace=\"demo\"" in page and "yomori-usage" in page and "data-yomori-home" not in page
        # 띠 문구: "사용량 제한 1M / 10M - 09:00 리셋". 가격과 무료 몫은 띠에 없다
        assert "'사용량 제한 '" in page and "' 리셋'" in page and "정가" not in page and "무료 몫" not in page
        # 앱의 고정된 틀(구체, 관리)이 띠 밑에 놓이게 #root가 그 기준이 된다
        assert "margin-top:24px!important;transform:translate(0)" in page
        assert client.post("/api/kanji/明/confirm", headers=PUBLIC).json()["code"] == "read_only"
        # 넣기에서 확정하기의 맞음과 지우기도 데모에서는 막힌다
        for method, path in (("POST", "/api/relations/1/confirm"), ("POST", "/api/examples/1/confirm"),
                             ("DELETE", "/api/relations/1"), ("DELETE", "/api/examples/1")):
            assert client.request(method, path, headers=PUBLIC).json()["code"] == "read_only", path
        assert client.get("/api/lab/runs").status_code == 403
        assert client.get("/api/tools/x").status_code == 403
        # 예시 서버는 관문과 함께 내려간다
        process = client.app.state.example.process
    assert process.poll() is not None


def test_without_example_dir_there_is_no_example(tmp_path):
    with TestClient(create_gateway(settings_for(tmp_path), pump_seconds=3600)) as client:
        assert client.get("/example").status_code == 404
        assert client.get("/", follow_redirects=False).headers["location"] == "/login"


def test_broken_example_folder_fails_fast_and_is_not_created(tmp_path):
    settings = example_settings(tmp_path)
    (settings.example_dir / "yomori.sqlite3").unlink()
    with TestClient(create_gateway(settings, pump_seconds=3600), base_url="https://example.ts.net") as client:
        client.get("/example")
        started = time.monotonic()
        answers = [client.get("/api/status").json()["code"] for _ in range(3)]
        assert answers == ["example_unreachable"] * 3
        # 실패한 뒤에는 다시 띄우지 않고 바로 거절한다
        assert time.monotonic() - started < 2
        assert client.app.state.example.process is None
    assert not (settings.example_dir / "yomori.sqlite3").exists()


def test_gateway_parts_only_on_whole_html(tmp_path):
    settings = example_settings(tmp_path)
    with TestClient(create_gateway(settings, pump_seconds=3600), base_url="https://example.ts.net") as client:
        partial = client.get("/", headers={"range": "bytes=0-9"})
        assert "yomoriSpace" not in partial.text and "yomori-usage" not in partial.text
        whole = client.get("/")
        assert "yomoriSpace" in whole.text and "var no=" not in whole.text  # 데모에는 넣기가 없다
        # 데모와 내 단어장은 같은 index.html을 낸다. 고친 화면은 받아 두지 않고, 304로 다른 쪽 것을 다시 쓰지 않는다
        assert whole.headers["cache-control"] == "no-store"
        assert "etag" not in whole.headers and "last-modified" not in whole.headers
        again = client.get("/", headers={"accept": "text/html", "if-none-match": '"x"',
                                         "if-modified-since": "Mon, 01 Jan 2035 00:00:00 GMT"})
        assert again.status_code == 200 and "yomoriSpace" in again.text


def test_space_script_goes_before_the_app_in_head():
    page = b"<html><head><script type=module src=/a.js></script></head><body><div id=root></div></body></html>"
    out = with_gateway_parts(page, "text/html", head=space_script("mine"), tail=b"<!--t-->")
    assert out.index(b"yomoriSpace") < out.index(b"</head>") < out.index(b"yomori-usage") < out.index(b"<!--t-->")
    assert out.count(b"yomoriSpace") == 1
    with pytest.raises(AssertionError):
        space_script("x")


# 처음부터 시작(id 코드)

def start_settings(tmp_path: Path, **changes) -> GatewaySettings:
    return settings_for(tmp_path, public_url="https://example.ts.net", start_enabled=True, dev_login=False, **changes)


PUBLIC = {"origin": "https://example.ts.net"}


def start(client: TestClient, headers: dict[str, str] | None = None):
    return client.post("/start", headers={**PUBLIC, **(headers or {})}, follow_redirects=False)


def test_start_gives_an_id_cookie_without_showing_the_code(tmp_path):
    settings = start_settings(tmp_path)
    with TestClient(create_gateway(settings, pump_seconds=3600), base_url="https://example.ts.net") as client:
        assert client.post("/start").status_code == 403  # Origin 없음
        answer = start(client)
        assert answer.status_code == 201 and answer.json() == {"space": "mine"}
        cookies = answer.headers.get_list("set-cookie")
        id_cookie = next(c for c in cookies if c.startswith("yomori_id="))
        assert "HttpOnly" in id_cookie and "Secure" in id_cookie and "samesite=lax" in id_cookie.lower()
        assert f"Max-Age={settings.id_days * 86400}" in id_cookie
        assert any(c.startswith("yomori_view=mine") for c in cookies)
        code = client.cookies["yomori_id"]
        assert re.fullmatch(r"([A-HJ-NP-Z2-9]{5}-){3}[A-HJ-NP-Z2-9]{5}", code)
        # 코드는 쿠키에만 있다. 관문의 응답 본문에는 나오지 않는다
        assert code not in answer.text and code not in client.get("/auth/me").text
        me = client.get("/auth/me").json()
        assert me["provider"] == "code" and me["admin"] is False
        status = client.get("/api/status").json()
        assert status["read_only"] is False and status["queue_length"] == 0
        # 넣기에서 확정하기: 내 단어장에서는 지우기와 맞음이 인스턴스까지 간다(없는 번호라 인스턴스가 404로 답한다)
        for method, path in (("DELETE", "/api/examples/999999"), ("DELETE", "/api/relations/999999"),
                             ("POST", "/api/examples/999999/confirm"), ("POST", "/api/relations/999999/confirm")):
            answer_ = client.request(method, path, headers=PUBLIC)
            assert answer_.status_code == 404 and answer_.json()["code"] != "forbidden", (method, path)
        assert client.get("/api/imports/999999/to-confirm").status_code == 404
        # 다시 눌러도 새 id를 만들지 않는다
        assert start(client).status_code == 200
        assert len(client.app.state.store.users()) == 1
        # 관문은 코드를 그대로 두지 않는다(해시만)
        raw = code.replace("-", "")
        assert raw.encode() not in settings.database.read_bytes()
        # 코드로 이어 하기는 없다
        assert client.post("/continue", data={"code": code}, headers=PUBLIC).status_code != 303
        # 맞지 않는 코드의 쿠키는 아무도 아니다(내 단어장이 없는 사람이라 API는 닿지 않는다)
        client.cookies.clear()
        client.cookies.set("yomori_id", "ABCDE-FGHJK-LMNPQ-RSTUV")
        assert client.get("/api/status").status_code == 401


def test_menu_switches_between_demo_and_my_vocabulary(tmp_path):
    settings = example_settings(tmp_path, start_enabled=True, dev_login=False)
    with TestClient(create_gateway(settings, pump_seconds=3600), base_url="https://example.ts.net") as client:
        assert client.get("/gw/space").json() == {"space": "demo", "has_mine": False, "start": True}
        assert start(client).status_code == 201
        # 시작하면 내 단어장이다
        assert client.get("/gw/space").json() == {"space": "mine", "has_mine": True, "start": True}
        assert client.get("/api/status").json()["read_only"] is False
        assert "window.yomoriSpace=\"mine\"" in client.get("/").text
        # 데모로 바꾸면 읽기 전용, 다시 내 단어장으로(안내 없이)
        assert client.post("/gw/space", headers=PUBLIC, json={"space": "demo"}).json() == {"space": "demo"}
        assert client.get("/api/status").json()["read_only"] is True
        assert client.get("/gw/space").json()["space"] == "demo"
        assert client.post("/gw/space", headers=PUBLIC, json={"space": "mine"}).status_code == 200
        assert client.get("/api/status").json()["read_only"] is False
        # 마지막에 고른 쪽이 남는다(쿠키는 id와 같이 오래)
        assert client.cookies["yomori_view"] == "mine"
        # 잘못된 값, 다른 곳에서 온 요청, 큰 본문
        assert client.post("/gw/space", headers=PUBLIC, json={"space": "lab"}).status_code == 400
        assert client.post("/gw/space", headers={"origin": "https://evil.example"}, json={"space": "demo"}).status_code == 403
        assert client.post("/gw/space", headers=PUBLIC, content=b"x" * 5000).status_code == 413


def test_space_is_not_offered_without_the_public_practice(tmp_path):
    with TestClient(create_gateway(settings_for(tmp_path), pump_seconds=3600)) as client:
        assert client.get("/gw/space").status_code == 404
        assert client.get("/gw/practice").status_code == 404


def test_one_ip_cannot_make_many_ids(tmp_path):
    settings = start_settings(tmp_path, ids_per_ip_hour=2, ids_per_hour=4, socket=tmp_path / "gw.sock")
    with TestClient(create_gateway(settings, pump_seconds=3600), base_url="https://example.ts.net") as client:
        def fresh(ip: str, spoof: str = ""):
            client.cookies.clear()
            forwarded = f"{spoof}, {ip}" if spoof else ip
            return start(client, {"x-forwarded-for": forwarded}).status_code

        assert [fresh("203.0.113.1"), fresh("203.0.113.1")] == [201, 201]
        # 앞에 다른 값을 꾸며 넣어도 tailscaled가 붙인 마지막 값으로 센다
        assert fresh("203.0.113.1", spoof="198.51.100.9") == 429
        assert [fresh("203.0.113.2"), fresh("203.0.113.3")] == [201, 201]
        # 모두 합친 한도
        assert fresh("203.0.113.4") == 429
        assert len(client.app.state.store.users()) == 4


def practice_folder(tmp_path: Path) -> tuple[Path, Path]:
    """가짜 테스터 샘플(어휘 노트 셋)과 안내 문서."""
    notes = tmp_path / "practice" / "notes"
    notes.mkdir(parents=True)
    (notes / "JLPT N1 01.md").write_text("硬い かたい 단단하다\n", encoding="utf-8")
    (notes / "JLPT N2 02.md").write_text("川 かわ 강\n", encoding="utf-8")
    (notes / "JLPT N2 01.md").write_text("山 やま 산\n山道 やまみち 산길\n", encoding="utf-8")
    guide = tmp_path / "practice" / "안내.md"
    guide.write_text("# 안내\n\n## 확인해 볼 것\n\n- 山의 읽기\n"
                     "- [고리](https://example.org/x) [안쪽](notes/x.md) [나쁜](javascript:alert(1))\n", encoding="utf-8")
    return notes, guide


def test_samples_are_offered_for_new_import_with_names_and_source(tmp_path):
    notes, guide = practice_folder(tmp_path)
    settings = start_settings(tmp_path, practice_notes=notes, practice_guide=guide, practice_first="JLPT N2 01")
    with TestClient(create_gateway(settings, pump_seconds=3600), base_url="https://example.ts.net") as client:
        info = client.get("/gw/practice").json()
        # 시작 전의 안내: 노트가 가는 곳(OpenAI, jev)과 한도. 샘플 안내 문서의 내용은 싣지 않는다
        assert "OpenAI" in info["notice"] and "jev" in info["notice"] and "6,000,000" in info["limits"]
        assert "확인해 볼 것" not in json.dumps(info, ensure_ascii=False)
        # 샘플: 맨 앞의 노트, 같은 묶음(JLPT N2), 나머지. 이름과 파일 이름과 글
        assert [sample["name"] for sample in info["samples"]] == ["JLPT N2 01", "JLPT N2 02", "JLPT N1 01"]
        assert info["samples"][0] == {"name": "JLPT N2 01", "file": "JLPT N2 01.md", "text": "山 やま 산\n山道 やまみち 산길\n"}
        assert info["source"] == "샘플: OpenJLPT 기반, CC BY-SA 4.0" and info["guide"] == "/gw/practice/guide"
        # 출처 줄이 가리키는 안내 문서(바깥 고리만 고리로)
        page = client.get("/gw/practice/guide")
        assert page.status_code == 200 and "<h3>확인해 볼 것</h3>" in page.text
        assert "href='https://example.org/x'" in page.text and "notes/x.md" not in page.text and "javascript:" not in page.text
        # 메뉴에서 바로 넣던 길은 없다
        start(client)
        assert client.post("/start/sample", json={"sample": 0}, headers=PUBLIC).status_code in (403, 404, 405)  # 관문의 경로 정책이 모르는 주소를 막는다
        # 앱은 고른 샘플을 그 이름의 파일로 보낸다. 그러면 넣기 목록에 샘플의 이름이 보인다
        user = client.get("/auth/me").json()["user"]
        asked = client.post("/api/imports/note", headers=PUBLIC, data={"mode": "v2"},
                            files={"file": ("JLPT N2 01.md", info["samples"][0]["text"].encode(), "text/markdown")})
        assert asked.status_code in (200, 201), asked.text
        if asked.json().get("status") == "ask":  # 판별기 키가 없는 시험에서는 형식을 묻는다
            chosen = client.post(f"/api/imports/note/{asked.json()['draft']}/format", headers=PUBLIC,
                                 json={"format": "vocab", "mode": "v2"})
            assert chosen.status_code in (200, 201), chosen.text
        with sqlite3.connect(database(settings, user)) as connection:
            assert connection.execute("SELECT note, source FROM run").fetchall() == [("JLPT N2 01.md", "file")]


def test_check_samples_are_a_second_group_without_the_answer_key(tmp_path):
    """검수 샘플(일부러 틀린 곳이 있는 노트). 정답표와 안내, macOS가 남기는 `._*`는 내보내지 않는다."""
    notes, guide = practice_folder(tmp_path)
    (notes / "._JLPT N2 01.md").write_bytes(b"\x00\x05\x16\x07apple")
    root = tmp_path / "check"
    checks = root / "어휘"
    checks.mkdir(parents=True)
    (root / "index.md").write_text("| 검수 N2 01 | 温宝 → 温室 |\n", encoding="utf-8")
    (root / "검수 테스트 안내.md").write_text("오류를 일부러 넣었다\n", encoding="utf-8")
    (checks / "검수 N1 01.md").write_text("購人 こうにゅう 구입\n", encoding="utf-8")
    (checks / "검수 N2 01.md").write_text("温宝 おんしつ 온실\n", encoding="utf-8")
    (checks / "._검수 N2 01.md").write_bytes(b"\x00\x05\x16\x07apple")
    (checks / "index.md").write_text("정답표\n", encoding="utf-8")
    settings = start_settings(tmp_path, practice_notes=notes, practice_guide=guide, practice_first="JLPT N2 01",
                              practice_check_notes=checks)
    with TestClient(create_gateway(settings, pump_seconds=3600), base_url="https://example.ts.net") as client:
        info = client.get("/gw/practice").json()
        assert [sample["name"] for sample in info["samples"]] == ["JLPT N2 01", "JLPT N2 02", "JLPT N1 01"]
        # 같은 급수(N2)를 먼저. 이름과 파일 이름과 글만
        assert info["check_samples"] == [
            {"name": "검수 N2 01", "file": "검수 N2 01.md", "text": "温宝 おんしつ 온실\n"},
            {"name": "검수 N1 01", "file": "검수 N1 01.md", "text": "購人 こうにゅう 구입\n"},
        ]
        dumped = json.dumps(info, ensure_ascii=False)
        assert "温室" not in dumped and "정답표" not in dumped and "일부러 넣었다" not in dumped and "apple" not in dumped
        assert info["source"] == "샘플: OpenJLPT 기반, CC BY-SA 4.0"
    # 검수 샘플만 있어도 출처 줄은 있다
    (tmp_path / "only").mkdir()
    only = start_settings(tmp_path / "only", practice_check_notes=checks)
    with TestClient(create_gateway(only, pump_seconds=3600), base_url="https://example.ts.net") as client:
        info = client.get("/gw/practice").json()
        assert info["samples"] == [] and len(info["check_samples"]) == 2 and info["source"]


def test_samples_are_not_offered_without_notes(tmp_path):
    settings = start_settings(tmp_path)
    with TestClient(create_gateway(settings, pump_seconds=3600), base_url="https://example.ts.net") as client:
        info = client.get("/gw/practice").json()
        assert info["samples"] == [] and info["check_samples"] == [] and info["source"] == "" and info["guide"] is None
        assert client.get("/gw/practice/guide").status_code == 404


def test_start_is_refused_when_users_are_full(tmp_path):
    # id 코드 사용자의 자리는 로그인 사용자와 따로 센다
    settings = start_settings(tmp_path, max_users=0, max_code_users=1)
    with TestClient(create_gateway(settings, pump_seconds=3600), base_url="https://example.ts.net") as client:
        assert start(client).status_code == 201
        client.cookies.clear()
        full = start(client)
        assert full.status_code == 503 and "자리가 다 찼습니다" in full.json()["message"]


def test_mcp_registrations_follow_instances_and_stay_within_the_ports(tmp_path):
    import subprocess

    from yomori.gateway.registry import Registry

    calls: list[list[str]] = []
    entries = {"yomori-gw-8812": "enabled", "yomori-gw-9999": "enabled", "yomori-gw-88123": "enabled",
               "yomori-view-8790": "enabled"}
    broken = {"yomori-gw-8813"}  # Hermes가 0으로 끝나도 꺼진 등록을 남기는 경우

    def run(command, **kwargs):
        args = command[command.index("mcp") + 1:]
        assert command[1:3] == ["-p", "yomori"]
        if args[0] != "list":
            calls.append(args)
        if args[0] == "add":
            entries[args[1]] = "disabled" if args[1] in broken else "enabled"
        elif args[0] == "remove":
            entries.pop(args[1], None)
        listed = "".join(f"  {name}   python  all  ✓ {state}\n" for name, state in entries.items())
        return subprocess.CompletedProcess(command, 0, stdout=listed if args[0] == "list" else "", stderr="")

    settings = settings_for(tmp_path, ports=(8811, 8812, 8813), mcp_register=True, max_registrations=2)
    registry = Registry(settings, run=run)
    # 뜰 때: 앞 관문이 남긴 이 관문의 포트 자리 등록만 지운다(다른 등록과 자리 밖의 포트는 그대로)
    registry.clear_leftovers()
    assert calls == [["remove", "yomori-gw-8812"]] and "yomori-gw-9999" in entries
    calls.clear()
    assert registry.ensure(8811) and registry.ensure(8811)
    assert calls == [["add", "yomori-gw-8811", "--command", settings.python,
                      "--env", "YOMORI_SERVER=http://127.0.0.1:8811", "--args", "-m", "yomori.mcp"]]
    assert registry.ensure(8812)
    # 상한과 자리 밖의 포트
    assert not registry.ensure(8813) and not registry.ensure(8790)
    # 0으로 끝났지만 꺼진 등록이 남으면 되지 않은 것으로 보고 지운다
    registry.registered.discard(8812)
    calls.clear()
    assert not registry.ensure(8813) and "yomori-gw-8813" not in entries
    assert calls[-1] == ["remove", "yomori-gw-8813"]
    assert registry.ensure(8812)
    calls.clear()
    registry.keep_only({8812})
    assert calls == [["remove", "yomori-gw-8811"]] and registry.registered == {8812}
    registry.clear()
    assert registry.registered == set()
    # 꺼 두면 Hermes를 부르지 않는다
    calls.clear()
    off = Registry(settings_for(tmp_path), run=run)
    assert off.ensure(8811) and calls == [] and off.ready(8811)


def test_a_new_mcp_registration_waits_until_the_hermes_daemon_loads_its_tools(tmp_path, monkeypatch):
    import subprocess
    from datetime import datetime

    from yomori.gateway.registry import Registry

    def run(command, **kwargs):
        listed = "  yomori-gw-8811   python  all  ✓ enabled\n" if command[-1] == "list" else ""
        return subprocess.CompletedProcess(command, 0, stdout=listed, stderr="")

    log_file = tmp_path / "hermes-agent.log"
    settings = settings_for(tmp_path, ports=(8811,), mcp_register=True, mcp_wait_seconds=70, hermes_log=log_file)
    registry = Registry(settings, run=run)
    added = 1_800_000_000.0
    monkeypatch.setattr("yomori.gateway.registry.time.time", lambda: added)
    # 앞 관문이 남긴 등록처럼 이 관문이 더하지 않은 것은 기다리지 않는다
    assert registry.ready(8811, now=added)
    assert registry.ensure(8811)
    stamp = lambda wall: datetime.fromtimestamp(wall).strftime("%Y-%m-%d %H:%M:%S,000")
    line = lambda wall, name: (f"{stamp(wall)} INFO tools.mcp_tool: MCP server '{name}' (stdio): registered 18 tool(s): "
                               f"mcp__x__lookup_word\n")
    # 로그가 없거나, 더하기 전의 줄(지난 등록)과 다른 등록의 줄만 있으면 기다린다
    assert not registry.ready(8811, now=added + 5)
    log_file.write_text(line(added - 600, "yomori-gw-8811") + line(added + 10, "yomori-gw-88110"))
    assert not registry.ready(8811, now=added + 20)
    # 데몬이 실었다는 줄이 보이면 70초 전이라도 된다. 한 번 되면 다시 보지 않는다
    log_file.write_text(log_file.read_text() + line(added + 30, "yomori-gw-8811"))
    assert registry.ready(8811, now=added + 31)
    log_file.unlink()
    assert registry.ready(8811, now=added + 32)
    # 줄이 끝내 없으면 70초가 지나서 된다
    registry.remove(8811)
    assert registry.ensure(8811)
    assert not registry.ready(8811, now=added + 69)
    registry.remove(8811)
    assert 8811 not in registry.added_at
    assert registry.ensure(8811)
    assert not registry.ready(8811, now=added + 69) and registry.ready(8811, now=added + 70)


def test_pump_does_not_start_a_worker_before_the_registration_is_ready(tmp_path, monkeypatch):
    manager = Instances(settings_for(tmp_path, max_workers=1, idle_seconds=100))
    started = []
    ready = {"now": False}
    monkeypatch.setattr(manager.registry, "ensure", lambda _port: True)
    monkeypatch.setattr(manager.registry, "ready", lambda _port: ready["now"])
    monkeypatch.setattr(manager, "start_worker", lambda instance: (started.append(instance.user_id),
                                                                    setattr(instance, "worker", FakeProcess())))
    monkeypatch.setattr(manager, "over_budget", lambda _user: None)
    manager.instances[1] = Instance(1, 9001, tmp_path, FakeProcess(), last_used=0)
    status = lambda _instance: {"queue_length": 3, "paused": False}
    manager.pump(now=100, status=status)
    assert started == [] and manager.instances[1].waiting_since == 100
    ready["now"] = True
    manager.pump(now=110, status=status)
    assert started == [1]


def test_new_vocabulary_starts_from_a_seed_copy_without_its_token_records(tmp_path):
    (tmp_path / "seed-maker").mkdir()
    seed_settings = settings_for(tmp_path / "seed-maker")
    seed_folder = Instances(seed_settings).prepare(1)
    seed = seed_folder / "yomori.sqlite3"
    with sqlite3.connect(seed) as connection:
        connection.execute("INSERT INTO kanji (char, meaning, status, edited, created_at, updated_at)"
                           " VALUES ('日', '날 일', '임시', 0, '2026-12-14', '2026-12-14')")
        connection.execute("INSERT INTO token_use (kind, tokens, used_at) VALUES ('relate', 5000, datetime('now'))")
    settings = start_settings(tmp_path, seed_database=seed)
    with TestClient(create_gateway(settings, pump_seconds=3600), base_url="https://example.ts.net") as client:
        start(client)
        user = client.get("/auth/me").json()["user"]
        assert client.get("/api/status").status_code == 200
        with sqlite3.connect(database(settings, user)) as connection:
            assert connection.execute("SELECT char FROM kanji").fetchall() == [("日",)]
            # 시드를 만들 때 쓴 토큰은 사용자의 하루 몫에 들지 않는다
            assert connection.execute("SELECT COUNT(*) FROM token_use").fetchone()[0] == 0
        assert client.get("/gw/usage").json()["users_today"] == 0
        # 시드는 그대로다(사본만 바뀐다)
        with sqlite3.connect(seed) as connection:
            assert connection.execute("SELECT COUNT(*) FROM token_use").fetchone()[0] == 1


def test_usage_bar_counts_all_users_today_and_prices_from_hermes_sessions(tmp_path, monkeypatch):
    hermes = tmp_path / "hermes-home"
    (hermes / "profiles" / "yomori").mkdir(parents=True)
    prices = tmp_path / "prices.json"
    prices.write_text(json.dumps({"m-free": {"input": 1.0, "cached_input": 0.1, "output": 10.0}}))
    web = tmp_path / "web"
    web.mkdir()
    (web / "index.html").write_text("<!doctype html><html><body><div id='root'></div></body></html>")
    settings = start_settings(tmp_path, prices_file=prices, allowed_models=("m-free",), users_daily_tokens=1_000_000,
                              web_dir=web)
    with TestClient(create_gateway(settings, pump_seconds=3600), base_url="https://example.ts.net") as client:
        start(client)
        # 내 단어장 화면에는 받지 않는 방식(B, C)의 단추를 숨기는 스크립트가 붙는다
        page = client.get("/").text
        assert 'var no=["B", "C", "에이전트 주도 · 단어", "에이전트 주도 · 카드"]' in page
        user = client.get("/auth/me").json()["user"]
        assert client.get("/api/status").status_code == 200  # 인스턴스(단어장)를 띄운다
        with sqlite3.connect(database(settings, user)) as connection:
            connection.execute("INSERT INTO token_use (kind, tokens, used_at) VALUES ('relate', 3100000, datetime('now'))")
        state = hermes / "profiles" / "yomori" / "state.db"
        with sqlite3.connect(state) as connection:
            connection.execute("CREATE TABLE sessions (cwd TEXT, model TEXT, started_at REAL, input_tokens INT,"
                               " cache_read_tokens INT, cache_write_tokens INT, output_tokens INT)")
            mine = str(settings.users_dir / f"u{user}" / "tmp" / "yomori-worker-x")
            connection.executemany("INSERT INTO sessions VALUES (?, ?, ?, ?, ?, ?, ?)", [
                (mine, "m-free", time.time(), 100_000, 2_000_000, 900_000, 100_000),
                ("/tmp/yomori-worker-8790", "m-free", time.time(), 9_000_000, 0, 0, 0),  # 관문 밖(세지 않는다)
                (mine, "m-free", time.time() - 3 * 86400, 9_000_000, 0, 0, 0),  # 지난날
            ])
        monkeypatch.setenv("HERMES_HOME", str(hermes))
        client.app.state.instances._usage = (-1e18, {})
        client.app.state.instances._daily = (-1e18, {})
        usage = client.get("/gw/usage").json()
        assert usage["users_today"] == 3_100_000 and usage["users_daily"] == 1_000_000
        # 100k × $1 + 2M × $0.1 + 900k × $1(캐시 쓰기 값이 없으면 입력 값) + 100k × $10 = $2.2
        assert usage["price_usd"] == 2.2 and usage["free"] is True and usage["estimate"] is False
        assert usage["waiting"] is True and usage["resets_at"] == "09:00"
        # 단가를 모르면 가격은 없다
        prices.write_text("{}")
        client.app.state.instances._usage = (-1e18, {})
        assert client.get("/gw/usage").json()["price_usd"] is None
        # 띠는 관문의 화면과 넘기는 화면에 붙는다
        assert "yomori-usage" in client.get("/choose").text
        assert "yomori-usage" in client.get("/").text


def test_ip_keys_group_ipv6_by_64():
    from yomori.gateway.app import ip_key

    assert ip_key("2001:db8:1:2:aaaa::1") == ip_key("2001:db8:1:2:bbbb::9") == "2001:db8:1:2::/64"
    assert ip_key("::ffff:203.0.113.7") == "203.0.113.7" and ip_key("203.0.113.7") == "203.0.113.7"
    # 로그인 전의 짧은 본문(POST /gw/space)이 크면 읽지 않는 것은 test_menu_switches_between_demo_and_my_vocabulary에서 본다


def test_leftover_dev_session_does_not_hide_the_id_code(tmp_path):
    settings = settings_for(tmp_path)  # 개발 모드에서 dev 세션을 만든다
    with TestClient(create_gateway(settings, pump_seconds=3600)) as client:
        dev = login(client, "carol")
    public = start_settings(tmp_path)
    with TestClient(create_gateway(public, pump_seconds=3600), base_url="https://example.ts.net") as client:
        start(client)
        client.cookies.set(COOKIE, dev["cookie"].split("=", 1)[1])
        assert client.get("/auth/me").json()["provider"] == "code"


def test_outside_import_is_mode_a_and_counts_as_a_note(tmp_path):
    # 단어 상세의 "단어장에 넣기"는 본문이 없고 방식이 워크플로 + 에이전트(A)로 정해져 있다. 관문은 그 방식을 보고, 노트 하나로 센다
    path = "/api/words/1/outside/1/import"
    settings = settings_for(tmp_path, allowed_modes=("v2", "agent"))
    with TestClient(create_gateway(settings, pump_seconds=3600)) as client:
        refused = client.post(path, headers=login(client, "alice"))
        assert refused.status_code == 403 and refused.json()["code"] == "mode_not_allowed"
    (tmp_path / "limit").mkdir()
    settings = settings_for(tmp_path / "limit", notes_per_day=1)
    with TestClient(create_gateway(settings, pump_seconds=3600)) as client:
        alice = login(client, "alice")
        put_card(client, alice)
        second = client.post(path, headers=alice)
        assert second.status_code == 429 and second.json()["code"] == "too_many_notes"

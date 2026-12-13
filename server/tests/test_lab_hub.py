"""v3 실험실의 허브: 피어 파일, 모든 피어의 넣기를 한 표로, 꺼진 피어, 표본과 판정 넘기기, POST /api/imports의 모델과 메모."""
import json
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from helpers import BACKEND_OPTIONS
from test_experiment_api import CARD
from test_import_run import notes, write  # noqa: F401  (fixture)
from yomori import lab
from yomori.main import create_app
from yomori.models import Run


class FakePeer:
    """127.0.0.1에 뜨는 작은 피어. 넣기 목록, 표본, 판정에 정해 둔 답을 하고 받은 판정을 적어 둔다."""

    def __init__(self, runs):
        self.runs = runs
        self.judgments = []
        peer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def answer(self, status, body):
                data = json.dumps(body).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):  # noqa: N802
                if self.path == "/api/experiment/runs":
                    self.answer(200, {"runs": peer.runs})
                elif self.path == "/api/experiment/runs/7/sample":
                    self.answer(200, {"run_id": 7, "fixes": [], "relations": [], "examples": [{"id": 1}]})
                else:
                    self.answer(404, {"code": "not_found", "message": "그런 넣기가 없습니다"})

            def do_POST(self):  # noqa: N802
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                if body.get("verdict") not in ("맞음", "틀림"):
                    self.answer(400, {"code": "bad_request", "message": "판정이 이상하다"})
                    return
                peer.judgments.append(body)
                self.answer(200, {"ok": True})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]
        self.url = f"http://127.0.0.1:{self.port}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def peer():
    found = FakePeer([{"run_id": 7, "mode": "B", "model": "gpt-6-luna", "tokens": 10}])
    yield found
    found.close()


def closed_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@pytest.fixture
def peers_file(tmp_path, monkeypatch):
    path = tmp_path / "peers.json"
    monkeypatch.setenv(lab.PEERS_FILE_ENV, str(path))

    def write_peers(entries):
        path.write_text(json.dumps({"peers": entries}, ensure_ascii=False), encoding="utf-8")
    return write_peers


@pytest.fixture
def client(session):
    with TestClient(create_app(), backend_options=BACKEND_OPTIONS) as client:
        yield client


# 피어 파일

def test_parse_peers_takes_only_local_http_servers():
    peers = lab.parse_peers({"peers": [
        {"id": "exp-B", "label": "실험 #1 B", "url": "http://127.0.0.1:8753"},
        {"id": "run-1", "label": "", "url": "http://localhost:8771/"},
        {"id": "far", "label": "먼 곳", "url": "http://192.0.2.1:8771"},
        {"id": "https", "url": "https://127.0.0.1:8772"},
        {"id": "path", "url": "http://127.0.0.1:8773/api"},
        {"id": "noport", "url": "http://127.0.0.1"},
        {"id": "bad id!", "url": "http://127.0.0.1:8774"},
        {"id": "exp-B", "label": "겹침", "url": "http://127.0.0.1:8775"},
        "줄이 아님",
    ]})
    assert peers == [lab.Peer("exp-B", "실험 #1 B", "http://127.0.0.1:8753", 8753),
                     lab.Peer("run-1", "run-1", "http://localhost:8771", 8771)]
    assert lab.parse_peers("틀린 파일") == []


def test_peers_file_is_read_again_on_every_call(tmp_path, peers_file):
    peers_file([{"id": "a", "label": "가", "url": "http://127.0.0.1:8771"}])
    assert [peer.id for peer in lab.load_peers()] == ["a"]
    peers_file([{"id": "a", "label": "가", "url": "http://127.0.0.1:8771"},
                {"id": "b", "label": "나", "url": "http://127.0.0.1:8772"}])
    assert [peer.id for peer in lab.load_peers()] == ["a", "b"]
    (tmp_path / "peers.json").write_text("{깨진", encoding="utf-8")
    assert lab.load_peers() == []


def test_peers_env_is_the_fallback_without_a_file():
    peers = lab.load_peers({lab.PEERS_ENV: "http://127.0.0.1:8751, http://example.com:80,http://localhost:8761"})
    assert [(peer.id, peer.port) for peer in peers] == [("p8751", 8751), ("p8761", 8761)]
    assert lab.load_peers({}) == []


# 모으기

def test_lab_runs_gathers_every_peer_and_marks_a_down_one(client, peer, peers_file):
    down = closed_port()
    peers_file([{"id": "exp-B", "label": "실험 #1 B", "url": f"http://127.0.0.1:{down}"},
                {"id": "run-1", "label": "실험실 #1", "url": peer.url}])
    body = client.get("/api/lab/runs").json()
    assert [(item["id"], item["state"], item["port"]) for item in body["peers"]] == [
        ("exp-B", "꺼짐", down), ("run-1", "켜짐", peer.port)]
    assert body["peers"][0]["message"].startswith("닿지 않습니다")
    assert body["runs"] == [{"run_id": 7, "mode": "B", "model": "gpt-6-luna", "tokens": 10,
                             "peer": "run-1", "peer_label": "실험실 #1", "port": peer.port, "hidden": False}]


def test_a_hidden_peer_is_still_gathered_and_marked(client, peer, peers_file):
    # 숨긴 서버(확인용)도 허브는 모은다. 빼는 것은 화면과 report다
    peers_file([{"id": "run-1", "label": "실험실 #1", "url": peer.url, "hidden": True},
                {"id": "run-2", "label": "실험실 #2", "url": peer.url, "hidden": "yes"}])
    body = client.get("/api/lab/runs").json()
    assert [(item["id"], item["hidden"]) for item in body["peers"]] == [("run-1", True), ("run-2", False)]
    assert [(run["peer"], run["hidden"]) for run in body["runs"]] == [("run-1", True), ("run-2", False)]


def test_lab_runs_without_peers_is_empty(client, peers_file):
    peers_file([])
    assert client.get("/api/lab/runs").json() == {"peers": [], "runs": []}


def test_a_peer_that_answers_badly_is_down(client, peers_file, monkeypatch):
    peers_file([{"id": "odd", "label": "이상함", "url": "http://127.0.0.1:8771"}])
    monkeypatch.setattr(lab, "call", lambda *args, **kwargs: (500, {"code": "x"}))
    body = client.get("/api/lab/runs").json()
    assert body["peers"][0]["state"] == "꺼짐" and body["runs"] == []


# 넘기기

def test_sample_and_judgment_go_to_the_peer(client, peer, peers_file):
    peers_file([{"id": "run-1", "label": "실험실 #1", "url": peer.url}])
    sample = client.get("/api/lab/run-1/runs/7/sample")
    assert sample.status_code == 200 and sample.json()["examples"] == [{"id": 1}]
    assert client.get("/api/lab/run-1/runs/8/sample").status_code == 404
    judgment = {"run_id": 7, "target": "example", "target_id": 1, "verdict": "맞음"}
    response = client.post("/api/lab/run-1/judgments", json=judgment)
    assert response.status_code == 200 and peer.judgments == [judgment]
    # 피어가 물리면 그 상태와 말을 그대로 준다
    response = client.post("/api/lab/run-1/judgments", json={**judgment, "verdict": "글쎄"})
    assert response.status_code == 400 and response.json()["message"] == "판정이 이상하다"
    assert client.post("/api/lab/run-1/judgments", json=[1]).status_code == 400
    assert len(peer.judgments) == 1


def test_unknown_and_down_peers(client, peers_file):
    down = closed_port()
    peers_file([{"id": "exp-A", "label": "실험 #1 A", "url": f"http://127.0.0.1:{down}"}])
    assert client.get("/api/lab/nope/runs/1/sample").json()["code"] == "not_found"
    response = client.post("/api/lab/exp-A/judgments",
                           json={"run_id": 1, "target": "example", "target_id": 1, "verdict": "맞음"})
    assert response.status_code == 502
    assert response.json() == {"code": "peer_down", "message": f"실험 #1 A({down})에 닿지 않습니다. 꺼져 있습니다"}


# POST /api/imports의 모델과 메모

def test_start_import_takes_model_and_memo(session, notes, client):
    write(notes, "0001.md", CARD)
    response = client.post("/api/imports", json={"mode": "B", "model": "gpt-6-luna", "memo": "작게"})
    assert response.status_code == 200
    run = session.scalars(select(Run)).one()
    assert (run.mode, run.model, run.memo) == ("B", "gpt-6-luna", "작게")


@pytest.mark.parametrize("body", [{"mode": "B", "model": "gpt 6"}, {"mode": "A", "memo": "가" * 201}])
def test_start_import_rejects_bad_fields(session, notes, client, body):
    write(notes, "0001.md", CARD)
    response = client.post("/api/imports", json=body)
    assert response.status_code == 400
    assert session.scalars(select(Run)).first() is None

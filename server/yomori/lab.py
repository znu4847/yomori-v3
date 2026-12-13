"""v3 실험실의 허브: 여러 서버(실험 서버, 실험실의 넣기마다의 서버)의 넣기를 한 표로 모으고, 표본과 판정을 그 서버로 넘긴다.

어느 서버를 모을지는 피어 파일(`YOMORI_LAB_PEERS_FILE`, JSON)에 있다. 부를 때마다 다시 읽어서 `tools/experiment lab new`가
새 넣기의 서버를 더하면 허브를 다시 띄우지 않아도 보인다. 파일이 없으면 `YOMORI_LAB_PEERS`(쉼표로 이은 주소)다.
피어는 이 기계의 서버(127.0.0.1, localhost)만 받는다. 허브가 다른 곳으로 요청을 넘기지 않게 한다.
"""
import json
import os
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, Request, build_opener

PEERS_FILE_ENV = "YOMORI_LAB_PEERS_FILE"
PEERS_ENV = "YOMORI_LAB_PEERS"
LOCAL_HOSTS = ("127.0.0.1", "localhost")
PEER_ID = re.compile(r"[A-Za-z0-9_-]{1,40}")
# 넣기 목록은 피어마다 이만큼 기다린다. 꺼진 피어는 연결이 바로 거절되므로 보통 더 빨리 끝난다
LIST_TIMEOUT = 5
# 표본과 판정은 한 피어만 부른다
PROXY_TIMEOUT = 15
UP, DOWN = "켜짐", "꺼짐"
# 환경의 프록시 설정을 타지 않는다. 피어는 늘 이 기계다
OPENER = build_opener(ProxyHandler({}))


@dataclass(frozen=True)
class Peer:
    id: str
    label: str
    url: str
    port: int
    # 확인용으로 돌린 서버. 허브는 그대로 모으고 넣기마다 hidden을 붙인다. 화면과 report가 기본으로 뺀다
    hidden: bool = False


def local_url(url: str) -> tuple[str, int] | None:
    """`http://127.0.0.1:8751`처럼 이 기계의 주소면 (끝의 /를 뺀 주소, 포트), 아니면 None."""
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return None
    if parts.scheme != "http" or parts.hostname not in LOCAL_HOSTS or port is None:
        return None
    if parts.path not in ("", "/") or parts.query or parts.fragment or parts.username or parts.password:
        return None
    return f"http://{parts.hostname}:{port}", port


def parse_peers(entries: Any) -> list[Peer]:
    """피어 파일의 `{"peers": [{"id", "label", "url", "hidden"?}]}`. 틀린 줄과 겹치는 id는 건너뛴다."""
    if isinstance(entries, dict):
        entries = entries.get("peers")
    peers: list[Peer] = []
    for entry in entries if isinstance(entries, list) else []:
        if not isinstance(entry, dict):
            continue
        peer_id, label, url = entry.get("id"), entry.get("label"), entry.get("url")
        found = local_url(url) if isinstance(url, str) else None
        if not isinstance(peer_id, str) or not PEER_ID.fullmatch(peer_id) or found is None:
            continue
        if any(peer.id == peer_id for peer in peers):
            continue
        name = label if isinstance(label, str) and label.strip() else peer_id
        peers.append(Peer(peer_id, name, *found, hidden=entry.get("hidden") is True))
    return peers


def load_peers(environ: dict[str, str] | None = None) -> list[Peer]:
    environ = os.environ if environ is None else environ
    path = environ.get(PEERS_FILE_ENV)
    if path:
        try:
            return parse_peers(json.loads(Path(path).read_text(encoding="utf-8")))
        except (OSError, ValueError):
            return []
    urls = [url.strip() for url in environ.get(PEERS_ENV, "").split(",") if url.strip()]
    return parse_peers([
        {"id": f"p{found[1]}", "label": str(found[1]), "url": url} for url in urls if (found := local_url(url))
    ])


def find_peer(peer_id: str) -> Peer | None:
    return next((peer for peer in load_peers() if peer.id == peer_id), None)


# HTTP

class PeerDown(Exception):
    pass


def call(method: str, url: str, body: Any = None, timeout: float = PROXY_TIMEOUT) -> tuple[int, Any]:
    """(상태, JSON 본문). 피어에 닿지 않거나 JSON이 아니면 PeerDown이다. HTTP 오류는 그 상태와 본문을 그대로 준다."""
    data = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
    request = Request(url, data=data, method=method, headers={"Content-Type": "application/json; charset=utf-8"})
    try:
        with OPENER.open(request, timeout=timeout) as response:  # noqa: S310  (127.0.0.1만, local_url)
            return response.status, json.load(response)
    except HTTPError as error:
        with error:
            try:
                return error.code, json.load(error)
            except ValueError:
                return error.code, {"code": "peer_error", "message": f"피어가 {error.code}로 답했습니다"}
    except (OSError, ValueError) as error:
        raise PeerDown(str(error)) from error


def peer_runs(peer: Peer) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """피어 하나의 줄(켜짐/꺼짐)과 넣기들. 넣기마다 피어의 id, 이름, 포트, 숨김을 붙인다."""
    head = {"id": peer.id, "label": peer.label, "url": peer.url, "port": peer.port, "hidden": peer.hidden}
    try:
        status, body = call("GET", f"{peer.url}/api/experiment/runs", timeout=LIST_TIMEOUT)
    except PeerDown as error:
        return {**head, "state": DOWN, "message": f"닿지 않습니다: {error}"}, []
    runs = body.get("runs") if status == 200 and isinstance(body, dict) else None
    if not isinstance(runs, list):
        return {**head, "state": DOWN, "message": f"넣기 목록을 받지 못했습니다({status})"}, []
    rows = [{**run, "peer": peer.id, "peer_label": peer.label, "port": peer.port, "hidden": peer.hidden}
            for run in runs if isinstance(run, dict)]
    return {**head, "state": UP, "message": None}, rows


def all_runs(peers: list[Peer]) -> dict[str, Any]:
    """피어 파일의 차례대로. 피어마다 따로 불러 하나가 느려도 다른 것을 기다리게 하지 않는다."""
    if not peers:
        return {"peers": [], "runs": []}
    with ThreadPoolExecutor(max_workers=min(16, len(peers))) as pool:
        found = list(pool.map(peer_runs, peers))
    return {"peers": [head for head, _ in found], "runs": [run for _, rows in found for run in rows]}

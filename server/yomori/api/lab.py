"""v3 실험실의 허브 API: 피어마다의 넣기를 한 표로, 표본과 판정은 그 피어로 넘긴다. 명세 "API"의 "실험실 허브"."""

from typing import Annotated, Any

from fastapi import APIRouter, Body
from fastapi.responses import JSONResponse

from yomori import lab

router = APIRouter(prefix="/api/lab")


def error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse({"code": code, "message": message}, status_code=status)


@router.get("/runs", response_model=None)
def lab_runs() -> dict[str, Any]:
    return lab.all_runs(lab.load_peers())


def forward(peer_id: str, method: str, path: str, body: Any = None) -> JSONResponse:
    peer = lab.find_peer(peer_id)
    if peer is None:
        return error(404, "not_found", "그런 피어가 없습니다")
    try:
        status, answer = lab.call(method, f"{peer.url}{path}", body)
    except lab.PeerDown:
        return error(502, "peer_down", f"{peer.label}({peer.port})에 닿지 않습니다. 꺼져 있습니다")
    return JSONResponse(answer, status_code=status)


@router.get("/{peer_id}/runs/{run_id}/sample", response_model=None)
def lab_sample(peer_id: str, run_id: int) -> JSONResponse:
    return forward(peer_id, "GET", f"/api/experiment/runs/{run_id}/sample")


@router.post("/{peer_id}/judgments", response_model=None)
def lab_judgment(peer_id: str, body: Annotated[Any, Body()] = None) -> JSONResponse:
    # 본문은 피어가 검사한다(POST /api/experiment/judgments). 허브는 그대로 넘긴다
    if not isinstance(body, dict):
        return error(400, "bad_request", "본문은 {run_id, target, target_id, verdict}여야 합니다")
    return forward(peer_id, "POST", "/api/experiment/judgments", body)

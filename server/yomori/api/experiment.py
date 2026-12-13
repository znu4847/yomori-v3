"""v3 비교 실험의 API: 카드 파일을 올려 넣기, 넣기마다의 숫자, 판정 표본과 판정. 명세 "API"의 "비교 실험"."""

from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile

from yomori import experiment, routes, values
from yomori.api.imports import busy_error, error, import_lock, summary
from yomori.config import get_settings
from yomori.db import get_session
from yomori.importer.run import ImportUnavailable, run_import
from yomori.models import Run

router = APIRouter()


@router.post("/api/imports/upload", response_model=None)
async def upload_import(
    request: Request, session: Annotated[Session, Depends(get_session)],
) -> dict[str, Any] | JSONResponse:
    try:
        form = await request.form()
    except Exception:
        return error(400, "bad_file", "파일을 받지 못했습니다")
    # 올리기는 한자 카드만 받는다. 에이전트(`agent`)는 카드의 워크플로(B)가 되고, 단어 전용인 C는 받지 않는다
    mode = form.get("mode") or "v2"
    if mode != routes.AGENT and mode not in values.AGENT_MODES:
        return error(400, "bad_mode", "방식은 v2, A, agent(에이전트 주도), B 가운데 하나여야 합니다")
    mode = routes.resolve(mode, routes.KANJI_CARD)
    if not routes.allowed(mode, routes.KANJI_CARD):
        return error(400, "mode_not_allowed", "에이전트 주도 · 단어(C)는 어휘와 표현 노트에만 씁니다. 카드 파일은 에이전트 주도(agent)나 B로 넣어야 합니다")
    try:
        lab = experiment.lab_fields(form)
    except experiment.UploadError as exc:
        return error(400, exc.code, str(exc))
    upload = form.get("file")
    if not isinstance(upload, UploadFile) or not upload.filename:
        return error(400, "bad_file", "파일을 골라야 합니다")
    try:
        name, text = experiment.card_text(upload.filename, await upload.read())
    except experiment.UploadError as exc:
        return error(400, exc.code, str(exc))
    # 파일 쓰기와 넣기는 오래 걸리고 막는 일이다. 이벤트 루프에서 하면 그동안 도구 호출(/api/tools/*)도 멈춘다.
    return await run_in_threadpool(start_upload, session, name, text, mode, lab)


def start_upload(
    session: Session, name: str, text: str, mode: str, lab: dict[str, str | None] | None = None,
) -> dict[str, Any] | JSONResponse:
    if not import_lock.acquire(blocking=False):
        return error(409, "conflict", "이미 넣기가 진행 중입니다")
    try:
        if (busy := busy_error(session)) is not None:
            return busy
        settings = get_settings()
        if not settings.notes_dir.is_dir():
            return error(409, "conflict", f"노트 폴더가 없습니다: {settings.notes_dir}")
        # 같은 이름이면 덮어쓴다. 같은 카드 파일을 고쳐 다시 넣는 일이 흔하다
        (settings.notes_dir / name).write_text(text, encoding="utf-8")
        run = run_import(session, settings, mode, **(lab or {}))
        return summary(run, sum(run.report["tasks"].values()))
    except ImportUnavailable as exc:
        return error(409, "conflict", str(exc))
    except Exception:
        return error(500, "server_error", "노트를 넣는 중 오류가 났습니다")
    finally:
        import_lock.release()


@router.get("/api/experiment/runs", response_model=None)
def experiment_runs(session: Annotated[Session, Depends(get_session)]) -> dict[str, Any]:
    return {"runs": experiment.all_runs(session)}


@router.get("/api/experiment/runs/{run_id}/sample", response_model=None)
def experiment_sample(run_id: int, session: Annotated[Session, Depends(get_session)]) -> dict[str, Any] | JSONResponse:
    run = session.get(Run, run_id)
    if run is None:
        return error(404, "not_found", "그런 넣기가 없습니다")
    return experiment.sample(session, run)


@router.post("/api/experiment/judgments", response_model=None)
def experiment_judgment(
    session: Annotated[Session, Depends(get_session)], body: Annotated[Any, Body()] = None,
) -> dict[str, Any] | JSONResponse:
    if not isinstance(body, dict):
        return error(400, "bad_request", "본문은 {run_id, target, target_id, verdict}여야 합니다")
    run_id, target, target_id, verdict = (body.get(key) for key in ("run_id", "target", "target_id", "verdict"))
    if (
        type(run_id) is not int or type(target_id) is not int
        or target not in values.JUDGMENT_TARGET or verdict not in values.JUDGMENT_VERDICT
    ):
        return error(400, "bad_request", "target은 fix, relation, example 가운데 하나이고 verdict는 맞음, 틀림, 애매 가운데 하나여야 합니다")
    if experiment.save_judgment(session, run_id, target, target_id, verdict) is None:
        return error(404, "not_found", "그런 넣기나 대상이 없습니다")
    return {"run_id": run_id, "target": target, "target_id": target_id, "verdict": verdict}

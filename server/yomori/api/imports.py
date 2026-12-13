from datetime import datetime
from threading import Lock
from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends
from fastapi.responses import JSONResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from yomori import values
from yomori.config import get_settings
from yomori.db import get_session
from yomori.importer.run import ImportUnavailable, run_import
from yomori.importer.tasks import ACTIVE_STATUSES
from yomori.models import Run, Task

router = APIRouter(prefix="/api/imports")
import_lock = Lock()


def error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse({"code": code, "message": message}, status_code=status)


def local_time(value: datetime | None) -> str | None:
    return value.astimezone().isoformat(timespec="seconds") if value is not None else None


def summary(run: Run, queued: int) -> dict[str, Any]:
    return {
        "id": run.id, "started_at": local_time(run.started_at),
        "created": run.created, "updated": run.updated, "skipped": run.skipped, "queued_tasks": queued,
    }


def busy_error(session: Session) -> JSONResponse | None:
    """v3: 앞 넣기의 작업(예문까지)이 남아 있으면 409다. 비교 실험은 넣기의 결과를 시각 구간으로 가르므로
    넣기가 겹치면 뒤 넣기가 앞 넣기의 결과를 가져간다."""
    from yomori.experiment import busy_run

    from yomori.experiment import active_tasks

    run = busy_run(session)
    if run is None:
        return None
    return error(
        409, "conflict",
        f"넣기 #{run.id} {run.mode}가 아직 돌고 있습니다(남은 작업 {active_tasks(session, run)}개). 끝난 뒤에 넣을 수 있습니다",
    )


def details(session: Session, run: Run | None) -> dict[str, Any] | JSONResponse:
    if run is None:
        return error(404, "not_found", "그런 실행 기록이 없습니다")
    queued = session.scalar(select(func.count()).select_from(Task).where(
        Task.run_id == run.id, Task.status.in_(ACTIVE_STATUSES),
    ))
    return {
        **summary(run, queued), "finished_at": local_time(run.finished_at),
        "tokens": run.tokens, "report": run.report,
    }


@router.post("", response_model=None)
def start_import(
    session: Annotated[Session, Depends(get_session)], body: Annotated[Any, Body()] = None,
) -> dict[str, Any] | JSONResponse:
    # v3: 본문 {"mode": "v2"|"A"|"B"|"C"}. 본문이나 mode가 없으면 v2다.
    # 노트 폴더는 형식이 섞여 있어 형식 하나로 정해지는 `agent`는 받지 않는다. B와 C는 표에 있는 항목만 에이전트가 맡는다
    # v3 실험실: model, provider, memo도 받는다(`tools/experiment lab new`). 검사는 올리기와 같다.
    from yomori.experiment import UploadError, lab_fields

    mode = body.get("mode", "v2") if isinstance(body, dict) else "v2"
    if body is not None and not isinstance(body, dict) or mode not in values.AGENT_MODES:
        return error(400, "bad_mode", "방식은 v2, A, B, C 가운데 하나여야 합니다")
    try:
        lab = lab_fields(body or {})
    except UploadError as exc:
        return error(400, exc.code, str(exc))
    if not import_lock.acquire(blocking=False):
        return error(409, "conflict", "이미 넣기가 진행 중입니다")
    try:
        if (busy := busy_error(session)) is not None:
            return busy
        run = run_import(session, get_settings(), mode, **lab)
        return summary(run, sum(run.report["tasks"].values()))
    except ImportUnavailable as exc:
        return error(409, "conflict", str(exc))
    except Exception:
        return error(500, "server_error", "노트를 넣는 중 오류가 났습니다")
    finally:
        import_lock.release()


@router.get("/latest", response_model=None)
def latest_import(session: Annotated[Session, Depends(get_session)]) -> dict[str, Any] | JSONResponse:
    # v3 노트 넣기: 줄에 서 있거나 취소한, 시작하지 않은 넣기는 뺀다. 줄의 넣기는 id가 작아도 늦게 시작할 수 있어
    # 시작한 때의 차례로 본다
    return details(session, session.scalar(
        select(Run).where(Run.started_at.is_not(None)).order_by(Run.started_at.desc(), Run.id.desc()).limit(1)
    ))


@router.get("/{id}", response_model=None)
def get_import(id: int, session: Annotated[Session, Depends(get_session)]) -> dict[str, Any] | JSONResponse:
    return details(session, session.get(Run, id))

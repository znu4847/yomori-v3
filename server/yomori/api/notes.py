"""v3 노트 넣기의 API: 화면에서 노트를 넣고(형식 판별, 줄 세우기), 넣기 목록, 워크플로 요약, 대기 취소. 명세 "v3 API".

오류의 모양은 다른 API와 같다(`error`). 넣기의 작업 목록과 작업별 기록은 다른 곳의 몫이다.
"""

import unicodedata
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile

from yomori import import_queue, note_format, values
from yomori.api.imports import error
from yomori.config import get_settings
from yomori.db import get_session
from yomori.models import Run

router = APIRouter(prefix="/api/imports")

SUFFIXES = (".md", ".txt")


class Refused(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.response = error(status, code, message)


def file_name(filename: str) -> str:
    """보일 이름. 폴더를 가리키는 부분은 버리고 NFC로 둔다. `.md`와 `.txt`만 받는다."""
    name = unicodedata.normalize("NFC", PureWindowsPath(PurePosixPath(filename).name).name).strip()
    stem, suffix = Path(name).stem.strip(), Path(name).suffix.lower()
    if suffix not in SUFFIXES or not stem or stem.startswith("."):
        raise Refused(400, "bad_file", ".md나 .txt 파일만 넣는다")
    return stem + suffix


def check_mode(format: str, mode: str) -> None:
    # 방식 B(카드 한 장에 에이전트 하나)는 한자 카드에만 쓴다. 다른 형식이면 조용히 바꾸지 않고 거절한다
    if mode == "B" and format != "kanji_card":
        raise Refused(400, "mode_not_allowed", "방식 B는 한자 카드에만 쓴다. v2나 A로 넣는다")


def enqueue(
    request: Request, session: Session, *, text: str, note: str, source: str, format: str, mode: str,
    probabilities: dict[str, float] | None,
) -> Run:
    check_mode(format, mode)
    stored = f"{import_queue.PASTE_NOTE}.md" if source == "paste" else note
    reading = note_format.read_as(format, stored, text)
    if reading.items == 0:
        raise Refused(422, "no_items", f"{note_format.LABELS[format]}로 읽은 항목이 없다. 형식이 맞는지 본다")
    run = import_queue.register(
        session, text=text, note=note, source=source, format=format, mode=mode, words=reading.words,
        probabilities=probabilities,
    )
    runner = getattr(request.app.state, "import_queue", None)
    if runner is not None:
        runner.wake()
    return run


def queued(session: Session, run: Run, status: int = 201) -> JSONResponse:
    state, _ = import_queue.status(session, run)
    body = {"id": run.id, "status": state, "position": import_queue.position(session, run), "format": run.format}
    return JSONResponse(body, status_code=status)


@router.post("/note", response_model=None)
async def put_note(request: Request, session: Annotated[Session, Depends(get_session)]) -> JSONResponse:
    try:
        form = await request.form()
    except Exception:
        return error(400, "bad_file", "파일이나 글을 받지 못했다")
    mode = form.get("mode") or "v2"
    if mode not in values.AGENT_MODES:
        return error(400, "bad_mode", "방식은 v2, A, B 가운데 하나다")
    upload, pasted = form.get("file"), form.get("text")
    has_file = isinstance(upload, UploadFile) and bool(upload.filename)
    has_text = isinstance(pasted, str) and pasted != ""
    if has_file and has_text:
        return error(400, "bad_file", "파일과 붙여넣은 글 가운데 하나만 보낸다")
    try:
        if has_file:
            note, source = file_name(upload.filename), "file"
            try:
                text = (await upload.read()).decode("utf-8-sig")
            except UnicodeDecodeError:
                raise Refused(400, "bad_file", "UTF-8로 읽지 못했다") from None
        elif has_text:
            note, source, text = import_queue.PASTE_NOTE, "paste", pasted
        else:
            raise Refused(400, "empty", "파일을 고르거나 글을 붙여넣는다")
        if not text.strip():
            raise Refused(400, "empty", "빈 글이다")
        # 판별기는 밖으로 부르는 일이라 이벤트 루프 밖에서 한다
        probabilities = await run_in_threadpool(note_format.classify, text)
        choice = note_format.decide(probabilities, get_settings().format_threshold)
        if choice == note_format.NOT_STUDY:
            share = round(probabilities[choice] * 100)
            raise Refused(422, "not_study_note", f"일본어 학습 노트가 아닌 것으로 판별했다(확률 {share}%). 넣지 않는다")
        if choice is None:
            draft = import_queue.save_draft(text, note, source, mode, probabilities)
            return JSONResponse({"status": "ask", "draft": draft.id, "probabilities": probabilities})
        run = await run_in_threadpool(
            enqueue, request, session, text=text, note=note, source=source, format=choice, mode=mode,
            probabilities=probabilities,
        )
    except Refused as exc:
        return exc.response
    return queued(session, run)


@router.post("/note/{draft_id}/format", response_model=None)
def choose_format(
    draft_id: str, request: Request, session: Annotated[Session, Depends(get_session)],
    body: Annotated[Any, Body()] = None,
) -> JSONResponse:
    format = body.get("format") if isinstance(body, dict) else None
    if format not in values.NOTE_FORMAT:
        return error(400, "bad_format", "형식은 kanji_card, vocab, expression 가운데 하나다")
    mode = body.get("mode")
    if mode is not None and mode not in values.AGENT_MODES:
        return error(400, "bad_mode", "방식은 v2, A, B 가운데 하나다")
    # 같은 초안을 두 번 불러도 워크플로는 하나다. 등록까지 그 초안의 잠금을 쥔다
    with import_queue.drafts_lock:
        import_queue.drop_old_drafts(import_queue.time.monotonic())
        draft = import_queue.drafts.get(draft_id)
    if draft is None:
        return error(404, "not_found", "그런 초안이 없거나 지났다. 노트를 다시 넣는다")
    with draft.lock:
        if draft.run_id is not None:
            run = session.get(Run, draft.run_id)
            if run is not None:
                return queued(session, run, 200)
        try:
            run = enqueue(
                request, session, text=draft.text, note=draft.note, source=draft.source, format=format,
                mode=mode or draft.mode, probabilities=draft.probabilities,
            )
        except Refused as exc:
            return exc.response
        draft.run_id = run.id
    return queued(session, run)


@router.get("", response_model=None)
def list_imports(session: Annotated[Session, Depends(get_session)]) -> dict[str, Any]:
    return {"items": import_queue.all_items(session)}


@router.get("/{id}/workflow", response_model=None)
def get_workflow(id: int, session: Annotated[Session, Depends(get_session)]) -> dict[str, Any] | JSONResponse:
    run = session.get(Run, id)
    if run is None:
        return error(404, "not_found", "그런 넣기가 없다")
    return import_queue.workflow(session, run)


@router.post("/{id}/cancel", response_model=None)
def cancel_import(id: int, session: Annotated[Session, Depends(get_session)]) -> dict[str, Any] | JSONResponse:
    run = session.get(Run, id)
    if run is None:
        return error(404, "not_found", "그런 넣기가 없다")
    if not import_queue.cancel(session, run):
        return error(409, "conflict", "대기 중인 넣기만 취소한다")
    return {"id": run.id, "status": "canceled"}

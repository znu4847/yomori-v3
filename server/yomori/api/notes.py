"""v3 노트 넣기의 API: 화면에서 노트를 넣고(형식 판별, 줄 세우기), 넣기 목록, 워크플로 요약, 대기 취소. 명세 "v3 API".

오류의 모양은 다른 API와 같다(`error`). 넣기의 작업 목록과 작업별 기록은 다른 곳의 몫이다.
"""

import asyncio
import json
import time
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.exceptions import HTTPException

from yomori import import_queue, note_format, routes, values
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
        raise Refused(400, "bad_file", ".md나 .txt 파일만 넣을 수 있습니다")
    return stem + suffix


# 요청이 받는 방식. `agent`(에이전트)는 형식이 정해질 때 그 형식의 워크플로(B나 C)로 바뀐다(`yomori/routes.py`)
REQUEST_MODES = (*values.AGENT_MODES, routes.AGENT)
BAD_MODE = "방식은 v2, A, agent(에이전트 주도) 가운데 하나여야 합니다. B와 C는 형식에 맞을 때만 직접 고를 수 있습니다"
NOT_ALLOWED = {
    "B": "에이전트 주도 · 카드(B)는 한자 카드에만 씁니다. 에이전트 주도(agent)로 넣으면 형식에 맞는 워크플로로 갑니다",
    "C": "에이전트 주도 · 단어(C)는 어휘와 표현 노트에만 씁니다. 에이전트 주도(agent)로 넣으면 형식에 맞는 워크플로로 갑니다",
}


def check_mode(format: str, mode: str) -> None:
    # 카드 에이전트(B)는 한자 카드에만, 단어 에이전트(C)는 어휘와 표현에만 쓴다. 직접 고른 것이 형식과 맞지 않으면
    # 조용히 바꾸지 않고 거절한다. 형식에 맞춰 가는 것은 `agent`다
    if not routes.allowed(mode, format):
        raise Refused(400, "mode_not_allowed", NOT_ALLOWED[mode])


def enqueue(
    request: Request, session: Session, *, text: str, note: str, source: str, format: str, mode: str,
    probabilities: dict[str, float] | None, decided_by: str,
) -> Run:
    # 에이전트를 고른 넣기는 형식이 정해진 지금 워크플로가 정해진다. 넣기에는 정해진 워크플로를 적는다
    mode = routes.resolve(mode, format)
    check_mode(format, mode)
    stored = f"{import_queue.PASTE_NOTE}.md" if source == "paste" else note
    reading = note_format.read_as(format, stored, text)
    # 읽은 항목은 한자 없는 항목을 빼기 전의 수로 본다. 다 빠지는 노트는 거절하지 않고 넣기를 만든다.
    # 줄에서 차례가 오면 읽은 뒤 까닭을 남기고 후속 작업 없이 끝난다(`import_queue.start_next`)
    if reading.items == 0:
        raise Refused(422, "no_items", f"{note_format.LABELS[format]}로 읽은 항목이 없습니다. 형식이 맞는지 봐야 합니다")
    # 읽힌 줄이 있어도 단어/읽기/뜻 꼴이 아니면(일본어 문장을 띄어 쓴 것, 표기에 일본어가 없는 것) 넣지 않는다.
    # 명세 "v3 워크플로"의 "학습 노트가 아닌 입력은 넣지 않는다"
    if reading.word_forms == 0:
        raise Refused(422, "not_word_lines", "단어/읽기/뜻 꼴의 줄이 없습니다. 일본어 단어와 읽기, 뜻을 한 줄에 적어야 합니다")
    run = import_queue.register(
        session, text=text, note=note, source=source, format=format, mode=mode, words=reading.words,
        probabilities=probabilities, decided_by=decided_by, threshold=get_settings().format_threshold,
    )
    runner = getattr(request.app.state, "import_queue", None)
    if runner is not None:
        runner.wake()
    return run


def queued(session: Session, run: Run, status: int = 201) -> JSONResponse:
    state, _ = import_queue.status(session, run)
    body = {"id": run.id, "status": state, "position": import_queue.position(session, run), "format": run.format}
    return JSONResponse(body, status_code=status)


# 폼에서 노트 말고 드는 것(경계, 칸의 머리, 방식, 요청 키)의 몫
FORM_OVERHEAD = 64 * 1024


BOM = b"\xef\xbb\xbf"


def too_large(limit: int) -> Refused:
    size = f"{limit // 1024}KB" if limit >= 1024 else f"{limit}바이트"
    return Refused(413, "too_large", f"노트가 너무 큽니다. {size}까지 받습니다")


def note_size(text: str) -> int:
    """노트의 크기. UTF-8 바이트이고 줄바꿈은 LF로 센다. 붙여넣은 글은 폼이 줄바꿈을 CRLF로 바꿔 보내므로,
    파일과 붙여넣은 글이 같은 노트에서 같은 크기가 되게 한다."""
    return len(text.replace("\r\n", "\n").encode("utf-8"))


async def read_upload(upload: UploadFile, limit: int) -> bytes:
    """상한을 넘는지 볼 만큼만 읽는다(앞의 BOM은 세지 않는다). 큰 파일을 통째로 메모리에 올리지 않는다.
    줄바꿈의 몫까지 넉넉히 읽은 뒤 `note_size`로 잰다."""
    data = await upload.read(2 * limit + len(BOM) + 1)
    text = data.removeprefix(BOM)
    if len(text) > 2 * limit or note_size(text.decode("utf-8", "replace")) > limit:
        raise too_large(limit)
    return data


# 요청 키: 화면이 "실행" 한 번에 하나 만들어 보내는 글(선택). 응답이 끊겨 같은 키로 다시 보내면 새로 만들지 않고
# 처음 것(줄에 선 넣기나 묻기의 초안)을 준다. 서버의 메모리에 초안과 같은 시간 둔다
KEY_LENGTH = 100


@dataclass
class Answered:
    created: float = field(default_factory=time.monotonic)
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    run_id: int | None = None
    ask: dict[str, Any] | None = None


answered: dict[str, Answered] = {}


def answer_for(key: str) -> Answered:
    now = time.monotonic()
    for old in [old for old, entry in answered.items() if now - entry.created > import_queue.DRAFT_SECONDS]:
        del answered[old]
    return answered.setdefault(key, Answered())


@router.post("/note", response_model=None)
async def put_note(request: Request, session: Annotated[Session, Depends(get_session)]) -> JSONResponse:
    limit = get_settings().note_max_bytes
    # 폼의 칸이 가질 수 있는 바이트. 노트의 크기(`note_size`)는 읽은 뒤에 잰다. 그 앞에서는 넉넉히 받는다:
    # multipart는 줄바꿈이 CRLF가 되어 2배까지, URL로 적은 폼(application/x-www-form-urlencoded)은 한 바이트가 `%E8`처럼
    # 3바이트, 줄바꿈은 `%0D%0A` 6바이트까지 는다
    multipart = request.headers.get("content-type", "").startswith("multipart/form-data")
    room = (2 * limit if multipart else 6 * limit) + FORM_OVERHEAD
    # 본문이 그보다 크게 온다고 알리면 폼을 읽기 전에 거절한다
    length = request.headers.get("content-length", "")
    if length.isdigit() and int(length) > room:
        return too_large(limit).response
    try:
        # 칸의 한도(Starlette의 기본 1MB)가 이 상한보다 먼저 걸려 틀린 까닭이 나가지 않게, 상한에 맞춘다
        form = await request.form(max_part_size=room, max_fields=10, max_files=2)
    except HTTPException as exc:
        # 길이를 알리지 않고 보낸 본문의 칸이 넘친 것. Starlette는 앱 안에서 이것을 400으로 바꿔 던진다
        if "maximum size" in str(exc.detail):
            return too_large(limit).response
        return error(400, "bad_file", "파일이나 글을 받지 못했습니다")
    except Exception:
        return error(400, "bad_file", "파일이나 글을 받지 못했습니다")
    key = form.get("request_key")
    if key is None or key == "":
        return await take_note(request, session, form, limit)
    if not isinstance(key, str) or len(key) > KEY_LENGTH:
        return error(400, "bad_key", f"request_key는 {KEY_LENGTH}자 안쪽의 글이어야 합니다")
    entry = answer_for(key)
    async with entry.lock:
        if entry.run_id is not None and (run := session.get(Run, entry.run_id)) is not None:
            return queued(session, run, 200)
        if entry.ask is not None and (draft := import_queue.drafts.get(entry.ask["draft"])) is not None:
            # 그 사이에 형식을 골라 넣기가 생겼으면 그 넣기를 준다
            if draft.run_id is not None and (run := session.get(Run, draft.run_id)) is not None:
                return queued(session, run, 200)
            return JSONResponse(entry.ask)
        response = await take_note(request, session, form, limit)
        if response.status_code == 201:
            entry.run_id = json.loads(response.body)["id"]
        elif response.status_code == 200:
            entry.ask = json.loads(response.body)
        return response


async def take_note(request: Request, session: Session, form: Any, limit: int) -> JSONResponse:
    mode = form.get("mode") or "v2"
    if mode not in REQUEST_MODES:
        return error(400, "bad_mode", BAD_MODE)
    upload, pasted = form.get("file"), form.get("text")
    has_file = isinstance(upload, UploadFile) and bool(upload.filename)
    has_text = isinstance(pasted, str) and pasted != ""
    if has_file and has_text:
        return error(400, "bad_file", "파일과 붙여넣은 글 가운데 하나만 보내야 합니다")
    try:
        if has_file:
            note, source = file_name(upload.filename), "file"
            try:
                text = (await read_upload(upload, limit)).decode("utf-8-sig")
            except UnicodeDecodeError:
                raise Refused(400, "bad_file", "UTF-8로 읽지 못했습니다") from None
        elif has_text:
            note, source, text = import_queue.PASTE_NOTE, "paste", pasted
            if note_size(text) > limit:
                raise too_large(limit)
        else:
            raise Refused(400, "empty", "파일을 고르거나 글을 붙여넣어야 합니다")
        if not text.strip():
            raise Refused(400, "empty", "빈 글입니다")
        # 가나도 한자도 없는 글(한국어, 영어 등)은 판별기에 묻기 전에 거절한다
        if not note_format.has_japanese(text):
            raise Refused(422, "no_japanese", "일본어(가나나 한자)가 없는 글입니다")
        # 판별기는 밖으로 부르는 일이라 이벤트 루프 밖에서 한다
        probabilities = await run_in_threadpool(note_format.classify, text)
        choice = note_format.decide(probabilities, get_settings().format_threshold)
        if choice == note_format.NOT_STUDY:
            share = round(probabilities[choice] * 100)
            raise Refused(422, "not_study_note", f"일본어 학습 노트가 아닌 것으로 판별했습니다(확률 {share}%)")
        if choice is None:
            draft = import_queue.save_draft(text, note, source, mode, probabilities)
            return JSONResponse({"status": "ask", "draft": draft.id, "probabilities": probabilities})
        run = await run_in_threadpool(
            enqueue, request, session, text=text, note=note, source=source, format=choice, mode=mode,
            probabilities=probabilities, decided_by="auto",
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
        return error(400, "bad_format", "형식은 kanji_card, vocab, expression 가운데 하나여야 합니다")
    mode = body.get("mode")
    if mode is not None and mode not in REQUEST_MODES:
        return error(400, "bad_mode", BAD_MODE)
    # 같은 초안을 두 번 불러도 워크플로는 하나다. 등록까지 그 초안의 잠금을 쥔다
    with import_queue.drafts_lock:
        import_queue.drop_old_drafts(import_queue.time.monotonic())
        draft = import_queue.drafts.get(draft_id)
    if draft is None:
        return error(404, "not_found", "그런 초안이 없거나 지났습니다. 노트를 다시 넣어야 합니다")
    with draft.lock:
        if draft.run_id is not None:
            run = session.get(Run, draft.run_id)
            if run is not None:
                return queued(session, run, 200)
        try:
            run = enqueue(
                request, session, text=draft.text, note=draft.note, source=draft.source, format=format,
                mode=mode or draft.mode, probabilities=draft.probabilities, decided_by="person",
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
        return error(404, "not_found", "그런 넣기가 없습니다")
    return import_queue.workflow(session, run)


@router.post("/{id}/cancel", response_model=None)
def cancel_import(id: int, session: Annotated[Session, Depends(get_session)]) -> dict[str, Any] | JSONResponse:
    run = session.get(Run, id)
    if run is None:
        return error(404, "not_found", "그런 넣기가 없습니다")
    if not import_queue.cancel(session, run):
        return error(409, "conflict", "대기 중인 넣기만 취소할 수 있습니다")
    return {"id": run.id, "status": "canceled"}

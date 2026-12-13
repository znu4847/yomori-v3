import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exception_handlers import http_exception_handler, request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException

from yomori.api.agent import router as agent_router
from yomori.api.browse import router as browse_router
from yomori.api.experiment import router as experiment_router
from yomori.api.fixes import router as fixes_router
from yomori.api.imports import router as imports_router
from yomori.api.lab import router as lab_router
from yomori.api.notes import router as notes_router
from yomori.api.tools import router as tools_router
from yomori.api.trace import router as trace_router
from yomori.config import Settings
from yomori.db import make_engine, make_session_factory
from yomori.import_queue import QueueRunner


async def server_error(_request: Request, _error: Exception) -> JSONResponse:
    return JSONResponse(status_code=500, content={"code": "server_error", "message": "서버에서 오류가 났다"})


# 주소가 없거나 그 주소에서 쓸 수 없는 메서드일 때. 틀이 내는 오류를 다른 오류와 같은 모양으로 바꾼다.
FRAMEWORK_ERRORS = {
    404: ("not_found", "그런 주소가 없다"),
    405: ("method_not_allowed", "이 주소에서 쓸 수 없는 메서드다"),
}


def under_api(request: Request) -> bool:
    path = request.url.path
    return path == "/api" or path.startswith("/api/")


async def http_error(request: Request, error: HTTPException) -> JSONResponse:
    known = FRAMEWORK_ERRORS.get(error.status_code)
    if known is None or not under_api(request):
        return await http_exception_handler(request, error)
    code, message = known
    return JSONResponse(
        status_code=error.status_code, content={"code": code, "message": message}, headers=error.headers,
    )


async def invalid_request(request: Request, error: RequestValidationError) -> JSONResponse:
    if not under_api(request):
        return await request_validation_exception_handler(request, error)
    broken = any(item.get("type") == "json_invalid" for item in error.errors())
    message = "JSON으로 읽을 수 없다" if broken else "받은 값의 형식이 맞지 않는다"
    return JSONResponse(status_code=400, content={"code": "invalid", "message": message})


def create_app(settings: Settings | None = None, *, run_queue: bool = True) -> FastAPI:
    """`run_queue`: v3 노트 넣기의 줄을 돌리는 스레드를 띄운다. 시험은 끄고 줄을 손으로 돌린다."""
    sessions = make_session_factory()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        engine = make_engine(settings)
        sessions.configure(bind=engine)
        runner = QueueRunner(sessions) if run_queue else None
        app.state.import_queue = runner
        if runner is not None:
            runner.start()
        try:
            yield
        finally:
            if runner is not None:
                runner.stop()
            engine.dispose()

    app = FastAPI(
        title="yomori", lifespan=lifespan, openapi_url=None,
    )
    app.state.sessions = sessions
    # 올리기(POST /api/imports/upload)를 넣기의 주소보다 먼저 둔다
    app.include_router(experiment_router)
    app.include_router(lab_router)
    # v3 노트 넣기(목록, 화면의 노트, 워크플로, 취소)
    app.include_router(notes_router)
    app.include_router(imports_router)
    app.include_router(agent_router)
    app.include_router(browse_router)
    app.include_router(fixes_router)
    app.include_router(tools_router)
    app.include_router(trace_router)
    # 예기치 않은 오류도 다른 오류와 같은 모양으로 답한다.
    app.add_exception_handler(Exception, server_error)
    app.add_exception_handler(HTTPException, http_error)
    app.add_exception_handler(RequestValidationError, invalid_request)
    # v3 비교 실험: 서버 하나가 빌드한 화면(web/dist)도 준다. 방식마다 서버를 띄울 때 화면 서버를 따로 두지 않는다.
    # API와 관리 화면의 주소가 먼저이고, 나머지 주소를 이 폴더에서 찾는다.
    if web_dir := os.environ.get("YOMORI_WEB_DIR"):
        app.mount("/", StaticFiles(directory=Path(web_dir).expanduser(), html=True), name="web")
    return app


app = create_app()

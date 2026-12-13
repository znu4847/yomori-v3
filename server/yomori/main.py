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
from yomori.api.confirm import router as confirm_router
from yomori.api.experiment import router as experiment_router
from yomori.api.fixes import router as fixes_router
from yomori.api.imports import router as imports_router
from yomori.api.lab import router as lab_router
from yomori.api.modes import router as modes_router
from yomori.api.notes import router as notes_router
from yomori.api.outside import router as outside_router
from yomori.api.tools import router as tools_router
from yomori.api.trace import router as trace_router
from yomori.api.usage import router as usage_router
from yomori.config import Settings, read_only_env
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


READ_METHODS = {"GET", "HEAD"}
READ_ONLY = {"code": "read_only", "message": "공개 데모는 읽기만 할 수 있습니다"}


def create_app(settings: Settings | None = None, *, run_queue: bool = True) -> FastAPI:
    """`run_queue`: v3 노트 넣기의 줄을 돌리는 스레드를 띄운다. 시험은 끄고 줄을 손으로 돌린다.

    읽기 전용(`YOMORI_READ_ONLY=1`, 공개 데모)이면 /api 아래의 쓰기 요청을 모두 막고(작업꾼과 MCP 도구의 주소 포함),
    줄도 돌리지 않는다. 줄은 뜰 때 멈춘 넣기를 오류로 적고 기다리는 넣기를 시작하므로 데이터베이스에 쓴다.
    """
    # get_settings()는 데이터 폴더를 만들므로 여기서는 부르지 않는다(모듈을 불러오기만 해도 app을 만든다)
    read_only = settings.read_only if settings is not None else read_only_env()
    run_queue = run_queue and not read_only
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
    # GET /api/status가 이 값을 그대로 알린다(막는 것과 알리는 것이 어긋나지 않게)
    app.state.read_only = read_only
    if read_only:
        @app.middleware("http")
        async def refuse_writes(request: Request, call_next):
            if request.method not in READ_METHODS and under_api(request):
                return JSONResponse(status_code=403, content=READ_ONLY)
            return await call_next(request)
    # 올리기(POST /api/imports/upload)를 넣기의 주소보다 먼저 둔다
    app.include_router(experiment_router)
    app.include_router(lab_router)
    # v3 노트 넣기(목록, 화면의 노트, 워크플로, 취소)
    app.include_router(notes_router)
    app.include_router(imports_router)
    app.include_router(agent_router)
    app.include_router(browse_router)
    app.include_router(outside_router)
    app.include_router(fixes_router)
    app.include_router(confirm_router)
    app.include_router(tools_router)
    app.include_router(trace_router)
    app.include_router(usage_router)
    app.include_router(modes_router)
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

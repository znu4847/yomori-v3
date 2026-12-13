"""v3: 에이전트의 도구. `POST /api/tools/{name}`. 본체는 `yomori/tools.py`에 있다.

`GET /api/tools`는 도구마다 이름, 갈래(보기, 쓰기), 한 줄 설명이다. 관리 화면의 에이전트 흐름이 읽는다.

본문은 `{"task_id": 정수, ...도구의 인자}`이고 응답은 `{"ok": bool, "result": ..., "message": str|null}`이다.
거절이 아닌 오류(작업이 진행 중이 아니다, 호출이 너무 많다)에는 `code`가 더 붙는다.
"""
from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from yomori.config import get_settings
from yomori.db import get_session
from yomori.tools import catalog, run_tool

router = APIRouter(prefix="/api/tools")


@router.get("")
def list_tools() -> dict[str, Any]:
    return {"items": catalog()}


@router.post("/{name}", response_model=None)
def call_tool(
    name: str, session: Annotated[Session, Depends(get_session)], body: Annotated[Any, Body()] = None,
) -> JSONResponse:
    response = run_tool(session, get_settings(), name, body)
    return JSONResponse(response.body, status_code=response.status)

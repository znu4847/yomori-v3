"""v3: 방식(v2, A, B, C)의 화면 이름과 한 줄 설명. `GET /api/modes`. 값은 `yomori/values.py`의 `MODE_NAMES`다.

화면은 코드 대신 이 이름을 쓰고, 여기에 없는 코드는 코드 그대로 보인다.
"""
from typing import Any

from fastapi import APIRouter

from yomori.values import MODE_NAMES

router = APIRouter(prefix="/api")


@router.get("/modes")
def list_modes() -> dict[str, Any]:
    return {"items": [{"code": code, "name": name, "about": about} for code, (name, about) in MODE_NAMES.items()]}

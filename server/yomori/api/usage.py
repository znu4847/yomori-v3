"""오늘 쓴 토큰과 가격. 본체는 `yomori/usage.py`다.

- `GET /api/usage/today`: 오늘(가장 가까운 지난 09:00부터) 쓴 토큰의 합, 종류별 합, 모델별 합, 정가 기준 가격,
  무료 몫 모델분과 그 밖, 다시 채워지는 때(`resets_at`). 하루 몫은 `/api/status`의 `token_limit`이다.
"""
from typing import Annotated, Any

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from yomori import usage
from yomori.db import get_session, utc_now

router = APIRouter(prefix="/api")


@router.get("/usage/today")
def usage_today(session: Annotated[Session, Depends(get_session)]) -> dict[str, Any]:
    return usage.today(session, utc_now())

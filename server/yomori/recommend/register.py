"""받은 추천 하나를 등록한다. 단어 추가(화면 입력)의 길을 그대로 지난다.

다른 것은 셋뿐이다. 읽기는 추천의 것(사전의 읽기)을 보내 읽기 고르기를 건너뛰고, 씨앗의 카테고리를
내가 고른 것으로 붙이고, 출처가 "추천"이다. `specs/workflow.md`의 "추천으로 들어오는 길"을 따른다.
"""
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from yomori.config import Settings
from yomori.intake.register import register
from yomori.models import Category, Recommendation, RecommendationItem


class AlreadyRegistered(RuntimeError):
    """이미 등록한 추천이다. 409로 답한다."""


def seed_categories(session: Session, round_: Recommendation) -> list[int]:
    """씨앗의 카테고리 가운데 아직 있는 것. 지워진 것을 보내면 단어 추가가 400으로 물린다."""
    ids = [seed["id"] for seed in round_.seeds if seed["kind"] == "category"]
    found = set(session.scalars(select(Category.id).where(Category.id.in_(ids)))) if ids else set()
    return [category_id for category_id in ids if category_id in found]


def register_item(session: Session, settings: Settings, item: RecommendationItem, now: datetime, *,
                  paused: bool) -> dict[str, Any]:
    if item.registered_at is not None:
        raise AlreadyRegistered("이미 등록한 추천이다")
    body = {
        "surface": item.surface, "readings": [item.reading],
        "categories": seed_categories(session, item.recommendation),
    }
    answer = register(session, settings, body, now, paused=paused, source="추천")
    if answer["result"] == "queued":
        row, = answer["items"]
        item.registered_at, item.word_id, item.intake_id = now, row["word_id"], row["id"]
        session.commit()
    return answer

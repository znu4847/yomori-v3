"""추천의 기록을 주소가 주는 모양으로 바꾼다. `specs/api.md`의 "추천"."""
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from yomori.importer.readings import hiragana
from yomori.intake import steps
from yomori.models import Intake, Recommendation, RecommendationItem, Task, Word
from yomori.recommend.build import Seed, earlier, label, load_seeds, seed_key


def round_status(task: Task | None, has_items: bool) -> str:
    """받는 중(waiting), 받음(done), 받지 못함(failed)."""
    if task is None:
        # 작업이 지워진 것은 관리 화면에서 지운 것뿐이다. 받은 것이 없으면 받지 못한 것으로 본다.
        return "done" if has_items else "failed"
    if task.status in ("대기", "진행 중"):
        return "waiting"
    return "done" if task.status == "끝남" else "failed"


def existing_words(session: Session, items: list[RecommendationItem]) -> dict[tuple[str, str], int]:
    """단어장에 이미 있는 말. 표기와 읽기(히라가나로 바꿔서)로 본다."""
    surfaces = {item.surface for item in items}
    if not surfaces:
        return {}
    found: dict[tuple[str, str], int] = {}
    for word in session.scalars(select(Word).where(Word.surface.in_(surfaces)).order_by(Word.id)):
        found.setdefault((word.surface, hiragana(word.reading)), word.id)
    return found


def item_view(item: RecommendationItem, existing: dict[tuple[str, str], int], intakes: dict[int, Intake],
              paused: bool) -> dict[str, Any]:
    intake = intakes.get(item.intake_id) if item.intake_id is not None else None
    if item.registered_at is not None:
        state, word_id = "registered", item.word_id
    elif (word_id := existing.get((item.surface, hiragana(item.reading)))) is not None:
        state = "exists"
    else:
        state = "new"
    progress = None
    if state == "registered" and intake is not None:
        status = "대기" if paused and intake.status in steps.ACTIVE else intake.status
        progress = {"status": status, "step": intake.step, "step_index": steps.step_index(intake.step)}
    return {
        "id": item.id, "surface": item.surface, "reading": item.reading, "glosses": item.glosses,
        "reason": item.reason, "state": state, "word_id": word_id, "intake": progress,
    }


def items_view(session: Session, items: list[RecommendationItem], paused: bool) -> list[dict[str, Any]]:
    existing = existing_words(session, items)
    intake_ids = [item.intake_id for item in items if item.intake_id is not None]
    intakes = {row.id: row for row in session.scalars(select(Intake).where(Intake.id.in_(intake_ids)))} \
        if intake_ids else {}
    return [item_view(item, existing, intakes, paused) for item in items]


def round_view(session: Session, round_: Recommendation, paused: bool) -> dict[str, Any]:
    items = list(session.scalars(select(RecommendationItem).where(
        RecommendationItem.recommendation_id == round_.id,
    ).order_by(RecommendationItem.position)))
    task = round_.task
    status = round_status(task, bool(items))
    return {
        "id": round_.id, "status": status,
        "reason": task.reason if task is not None and status == "failed" else None,
        "tokens": task.tokens if task is not None else 0,
        "created_at": round_.created_at.isoformat(timespec="seconds"),
        "items": items_view(session, items, paused),
    }


def seeds_view(session: Session, seeds: list[Seed], paused_until: datetime | None) -> dict[str, Any]:
    """그 씨앗으로 받은 추천 모두. 먼저 받은 것부터다."""
    rows = load_seeds(session, seeds)
    paused = paused_until is not None
    return {
        "seeds": [{"kind": seed.kind, "id": seed.id, "label": label(row)} for seed, row in zip(seeds, rows)],
        "rounds": [round_view(session, round_, paused) for round_ in earlier(session, seed_key(seeds))],
        "paused_until": paused_until.isoformat(timespec="seconds") if paused else None,
    }

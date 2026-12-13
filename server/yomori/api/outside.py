"""단어장에 없는 비슷한 말·반대말(명세 "화면/v3 단어 상세").

단어 상세가 그 단어에 남은 줄(`word_outside`)을 받고, 줄의 "단어장에 넣기"가 그 한 단어를 노트 한 줄로 만들어 넣기를
시작한다(형식은 어휘, 방식은 워크플로 + 에이전트, 곧 A). 넣기가 그 단어를 단어장에 넣으면 남긴 줄은 관련어로 이어지고
지워진다(`yomori.outside.settle`). 데모(읽기 전용)는 쓰기를 모두 막으므로 넣기는 시작되지 않는다.
"""
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from yomori import import_queue, outside, values
from yomori.agent.relate import link
from yomori.api.imports import error
from yomori.api.notes import Refused, enqueue, queued
from yomori.db import get_session
from yomori.importer.parse import written_with_kanji
from yomori.models import Run, WordOutside

router = APIRouter(prefix="/api")
DatabaseSession = Annotated[Session, Depends(get_session)]

# 화면의 두 묶음: 뜻이 비슷한 단어(동의, 유의), 뜻이 반대인 단어(반의)
SIMILAR = ("동의", "유의")


def active_import(session: Session, row: WordOutside) -> Run | None:
    """그 줄의 단어(표기, 읽기)를 "단어장에 넣기"로 넣는 중인 넣기. 같은 단어가 다른 단어의 줄에도 남아 있으면 그 줄에서
    누른 넣기도 같다. 줄에 서 있거나 도는 중인 것만 본다."""
    run_ids = session.scalars(select(WordOutside.import_run_id).where(
        WordOutside.surface == row.surface, WordOutside.reading == row.reading, WordOutside.import_run_id.is_not(None),
    ).distinct())
    for run_id in run_ids:
        run = session.get(Run, run_id)
        if run is not None and import_queue.status(session, run)[0] in ("queued", "running"):
            return run
    return None


def outside_rows(session: Session, word_id: int) -> dict[str, list[dict[str, Any]]]:
    """단어 상세의 `outside`. 비슷한 말(동의, 유의)과 반대말(반의)로 나눈다. 단어장에 들어온 단어는 넣기가 이미
    관련어로 이었으므로 여기 남지 않는다."""
    groups: dict[str, list[dict[str, Any]]] = {"similar": [], "opposite": []}
    rows = session.scalars(select(WordOutside).where(WordOutside.word_id == word_id).order_by(WordOutside.id))
    for row in rows:
        groups["similar" if row.kind in SIMILAR else "opposite"].append({
            "id": row.id, "surface": row.surface, "reading": row.reading, "kind": row.kind, "source": row.source,
            "importing": active_import(session, row) is not None,
            # 표기에 한자가 없는 단어는 넣기가 받지 않는다(명세 "v3 워크플로"의 "1. 읽기")
            "can_import": written_with_kanji(row.surface),
        })
    return groups


def note_line(row: WordOutside) -> str:
    """어휘 노트의 한 줄: 표기, 읽기. 사전에 한국어 뜻이 없어 뜻은 비운다(넣기의 검사가 "뜻이 없다"로 알린다)."""
    return f"{row.surface} {row.reading}\n"


@router.post("/words/{word_id}/outside/{outside_id}/import", response_model=None)
def import_outside(word_id: int, outside_id: int, request: Request, session: DatabaseSession) -> JSONResponse:
    row = session.get(WordOutside, outside_id)
    if row is None or row.word_id != word_id:
        return error(404, "not_found", "그런 줄이 없습니다")
    # 같은 단어를 이미 넣는 중이면 새로 만들지 않고 그 넣기를 준다(두 번 눌러도, 다른 단어의 줄에서 눌러도 하나다)
    running = active_import(session, row)
    if running is not None:
        row.import_run_id = running.id
        session.commit()
        return queued(session, running, status=200)
    # 그 사이 다른 넣기로 단어장에 들어왔으면 넣지 않고 지금 잇는다. 학습자가 고른 줄이라 사전이 가리킨 것도 잇는다
    other = outside.same_word(session, row.surface, row.reading)
    if other is not None:
        if other.id != row.word_id:
            link(session, row.word_id, other.id, row.kind, None, judged=False)
        session.delete(row)
        outside.settle(session, [other])
        session.commit()
        return JSONResponse(status_code=200, content={"linked": True, "word_id": other.id})
    if not written_with_kanji(row.surface):
        return error(422, "no_kanji", "표기에 한자가 없는 단어는 넣지 않습니다")
    try:
        run = enqueue(
            # 노트의 이름에 읽기까지 넣는다. 같은 표기의 다른 단어나 학습자가 올린 같은 이름의 노트를 덮지 않게
            request, session, text=note_line(row), note=f"{row.surface}({row.reading}).md", source="file",
            format="vocab", mode=values.OUTSIDE_IMPORT_MODE, probabilities=None, decided_by="person",
        )
    except Refused as exc:
        return exc.response
    row.import_run_id = run.id
    session.commit()
    return queued(session, run)

"""문법 페이지의 주소(39, 예문은 40). `specs/api.md`의 "문법"."""
from collections import Counter
from collections.abc import Sequence
from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, Response
from fastapi.responses import JSONResponse
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from yomori.db import get_session, utc_now
from yomori.importer.grammar_detail import pattern_hash
from yomori.importer.grammar_example import example_hash, examples_of, kanji_of, standing
from yomori.importer.grammar_highlight import highlights
from yomori.models import Fix, GrammarExample, GrammarItem, GrammarNote

router = APIRouter(prefix="/api")


def open_counts(session: Session) -> tuple[Counter[int], Counter[int]]:
    """열린 후보의 수. (노트마다, 문형마다)다. 노트의 수에는 그 노트에 붙은 것과 그 문형들에 붙은 것이 모두 든다."""
    by_note: Counter[int] = Counter()
    by_item: Counter[int] = Counter()
    rows = session.execute(
        select(Fix.grammar_note_id, Fix.grammar_item_id, GrammarItem.note_id)
        .outerjoin(GrammarItem, GrammarItem.id == Fix.grammar_item_id)
        .where(Fix.status == "대기", or_(Fix.grammar_note_id.is_not(None), Fix.grammar_item_id.is_not(None)))
    )
    for note_id, item_id, item_note_id in rows:
        by_note[note_id or item_note_id] += 1
        if item_id is not None:
            by_item[item_id] += 1
    return by_note, by_item


def example_shape(example: GrammarExample, item: GrammarItem) -> dict[str, Any]:
    return {
        "id": example.id, "sentence": example.sentence, "pieces": example.pieces, "korean": example.korean,
        "written_by": example.written_by, "unsure": example.unsure, "unsure_reason": example.unsure_reason,
        # 문형의 고정 부분이 있는 곳(42). 읽을 때마다 셈한다
        "highlights": highlights(item.pattern, kanji_of(item), example.sentence),
    }


def item_shape(item: GrammarItem, opened: int, examples: Sequence[GrammarExample] = ()) -> dict[str, Any]:
    # 한자 표기와 후리가나는 지금의 문형으로 받은 것만 보인다. 문형을 고친 뒤에는 다음 넣기가 다시 묻는다.
    current = item.detail_hash == pattern_hash(item.pattern)
    return {
        "id": item.id, "pattern": item.pattern, "meaning": item.meaning, "open": opened,
        "kanji": [
            {"text": form["text"], "spelling": form["spelling"], "ruby": form["ruby"], "rare": form["rare"]}
            for form in (item.kanji_forms or [])
        ] if current else [],
        "furigana": [
            {"text": entry["text"], "ruby": entry["ruby"]} for entry in (item.furigana or [])
        ] if current else [],
        # 예문은 지금의 문형과 뜻으로 쓴 것과 내가 쓰거나 고친 것만 보인다. 낡은 것은 다음 넣기가 다시 쓴다.
        "examples": [example_shape(example, item) for example in standing(examples, example_hash(item))[0]],
        "marked": item.marked,
    }


@router.get("/grammar")
def grammar_notes(session: Annotated[Session, Depends(get_session)]):
    by_note, _ = open_counts(session)
    notes = session.scalars(select(GrammarNote).order_by(GrammarNote.title, GrammarNote.id)).all()
    return {"notes": [
        {"id": note.id, "title": note.title, "items": len(note.items), "open": by_note[note.id]} for note in notes
    ]}


@router.get("/grammar/{note_id}", response_model=None)
def grammar_note(note_id: int, session: Annotated[Session, Depends(get_session)]):
    note = session.get(GrammarNote, note_id)
    if note is None:
        return JSONResponse(status_code=404, content={"code": "not_found", "message": "그런 문법 노트가 없다"})
    by_note, by_item = open_counts(session)
    examples = examples_of(session, [item.id for item in note.items])
    # 테마는 노트에 처음 나온 차례다. 같은 테마가 떨어져 다시 나와도 한 묶음이다.
    themes: dict[str, list[dict[str, Any]]] = {}
    for item in note.items:
        themes.setdefault(item.theme, []).append(item_shape(item, by_item[item.id], examples.get(item.id, [])))
    return {
        "id": note.id, "title": note.title, "open": by_note[note.id],
        "themes": [{"name": name, "items": items} for name, items in themes.items()],
    }


def missing_example() -> JSONResponse:
    return JSONResponse(status_code=404, content={"code": "not_found", "message": "그런 예문이 없다"})


@router.post("/grammar/examples/{example_id}/confirm", response_model=None)
def confirm_example(example_id: int, session: Annotated[Session, Depends(get_session)]):
    """"확인 필요"를 끈다. 예문은 그대로 두고 다시 보지 않는다."""
    example = session.get(GrammarExample, example_id)
    if example is None:
        return missing_example()
    example.unsure, example.unsure_reason, example.checked = False, None, True
    session.commit()
    return example_shape(example, example.item)


@router.delete("/grammar/examples/{example_id}", response_model=None)
def delete_example(example_id: int, session: Annotated[Session, Depends(get_session)]):
    """예문을 지운다. 모자란 자리는 다음 넣기가 다시 쓴다."""
    example = session.get(GrammarExample, example_id)
    if example is None:
        return missing_example()
    session.delete(example)
    session.commit()
    return Response(status_code=204)


@router.put("/grammar/items/{item_id}/mark", response_model=None)
def mark_item(item_id: int, session: Annotated[Session, Depends(get_session)], body: Annotated[Any, Body()] = None):
    """문형의 체크(44)를 켜거나 끈다. 시각은 처음 켠 때이고 끄면 비운다."""
    if not isinstance(body, dict) or not isinstance(body.get("marked"), bool):
        return JSONResponse(status_code=400, content={"code": "invalid", "message": "marked는 참이나 거짓이다"})
    item = session.get(GrammarItem, item_id)
    if item is None:
        return JSONResponse(status_code=404, content={"code": "not_found", "message": "그런 문형이 없다"})
    if body["marked"] and not item.marked:
        item.marked_at = utc_now()
    elif not body["marked"]:
        item.marked_at = None
    item.marked = body["marked"]
    session.commit()
    return {"id": item.id, "marked": item.marked}

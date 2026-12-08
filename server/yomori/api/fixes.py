"""고칠 후보의 주소. 모양은 `specs/api.md`의 "고칠 후보"에 있다."""
from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from yomori import notefix, review
from yomori.config import get_settings
from yomori.db import get_session, utc_now
from yomori.models import Fix, Kanji, Word

router = APIRouter(prefix="/api")
DatabaseSession = Annotated[Session, Depends(get_session)]
AnyBody = Annotated[Any, Body()]


KINDS = {"word": "word", "kanji": "kanji", "grammar": "grammar_item", "grammar_note": "grammar_note"}


def error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse({"code": code, "message": message}, status_code=status)


def shape(session: Session, fix: Fix) -> dict[str, Any]:
    """후보 하나. `current`는 적어 둔 값이 아니라 그 칸의 지금 값이다."""
    target = fix.target
    item, note = fix.grammar_item, fix.grammar_note
    # 노트에 붙은 후보(읽지 못한 줄, 빠진 제목 등)는 값을 고칠 수 없다. 노트에서 직접 고친다.
    value = fix.field in review.VALUE_FIELDS and note is None
    return {
        "id": fix.id,
        "kind": next(kind for kind, row in KINDS.items() if getattr(fix, row) is not None),
        "word": {"id": fix.word.id, "surface": fix.word.surface, "reading": fix.word.reading} if fix.word else None,
        "kanji": {"char": fix.kanji.char} if fix.kanji else None,
        "grammar": {
            "id": item.id, "pattern": item.pattern, "meaning": item.meaning, "theme": item.theme,
            "note": item.note.title, "note_id": item.note_id,
        } if item else None,
        "grammar_note": {"id": note.id, "title": note.title} if note else None,
        "field": fix.field,
        "current": review.current_value(session, target, fix.field, fix) if value else fix.current,
        "suggestion": fix.suggestion,
        "reason": fix.reason,
        "found_by": fix.found_by,
        "status": fix.status,
        "fixable": value,
    }


def open_fixes(session: Session, target: Word | Kanji) -> list[dict[str, Any]]:
    return [shape(session, fix) for fix in review.fixes_of(session, target, only_open=True)]


def find(session: Session, fix_id: int) -> Fix | JSONResponse:
    fix = session.get(Fix, fix_id)
    return fix if fix is not None else error(404, "not_found", "그런 후보가 없다")


@router.get("/fixes")
def list_fixes(session: DatabaseSession):
    fixes = session.scalars(select(Fix).where(Fix.status == review.OPEN).order_by(Fix.id)).all()
    return {"items": [shape(session, fix) for fix in fixes]}


@router.get("/fixes/pending")
def pending_fixes(session: DatabaseSession):
    return {"items": notefix.pending(session)}


@router.post("/fixes/applied", response_model=None)
def fixes_applied(session: DatabaseSession, body: AnyBody = None):
    if not isinstance(body, dict):
        return error(400, "invalid", "받는 것은 객체다")
    try:
        counts = notefix.record_results(session, body.get("results"), utc_now())
    except notefix.Invalid as exc:
        session.rollback()
        return error(400, "invalid", str(exc))
    session.commit()
    return counts


@router.post("/fixes/{id}/apply", response_model=None)
def apply_fix(id: int, session: DatabaseSession, body: AnyBody = None):
    fix = find(session, id)
    if isinstance(fix, JSONResponse):
        return fix
    if not isinstance(body, dict):
        return error(400, "invalid", "받는 것은 객체다")
    try:
        result = notefix.apply_fix(session, fix, body.get("value"), get_settings(), utc_now())
    except notefix.Invalid as exc:
        session.rollback()
        return error(400, "invalid", str(exc))
    except notefix.Unavailable as exc:
        session.rollback()
        return error(409, "conflict", str(exc))
    except Exception:
        session.rollback()
        raise
    session.commit()
    return result


@router.post("/fixes/{id}/confirm", response_model=None)
def confirm_fix(id: int, session: DatabaseSession):
    fix = find(session, id)
    if isinstance(fix, JSONResponse):
        return fix
    if fix.status == "고침":
        return error(409, "conflict", "이미 고친 후보다")
    target = fix.target
    if fix.status == review.OPEN:
        review.confirm(session, fix)
        session.commit()
    return {"id": fix.id, "status": fix.status, "needs_review": target.needs_review}

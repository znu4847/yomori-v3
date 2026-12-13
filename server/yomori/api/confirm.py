"""넣기에서 확정하기. 명세 "화면/v3 노트 넣기"의 "넣기에서 확정하기".

넣기 하나가 만든 고칠 후보, 에이전트의 관련어, 에이전트의 예문을 한 번에 준다. "이 넣기가 만든 것"은 결과 요약과 같은 길로
고른다(`experiment.result_queries`: 넣기가 시작한 때부터 다음 넣기가 시작하기 전까지 생긴 것). 그래서 묶음의 수가 결과 요약의
수와 어긋나지 않는다.
- 고칠 후보: 아직 닫히지 않은 것(대기)만. 고침과 맞음은 확인 목록과 같은 주소(`/api/fixes/{id}/apply`, `/confirm`)를 쓴다
- 관련어, 예문: 지운 것은 없으므로 보이지 않는다. 사람이 확정한 것(`edited`)은 `confirmed`로 알린다.
  에이전트가 다시 넣을 때 `edited`인 것은 덮거나 지우지 않는다(`agent/recheck.py`, `importer/example.py`)
넣기가 아직 도는 동안(대기, 진행 중)이나 취소된 넣기는 409다. 공개 데모의 쓰기는 `main.py`의 READ_ONLY가 막는다.
"""
from typing import Annotated, Any

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from yomori import import_queue, review
from yomori.api.fixes import shape as fix_shape
from yomori.db import get_session
from yomori.experiment import result_queries
from yomori.models import Example, Fix, Run, Word, WordRelation

router = APIRouter(prefix="/api")
DatabaseSession = Annotated[Session, Depends(get_session)]
# 확정 칸을 보이는 넣기의 상태: 끝남과 멈춤(오류)
SHOWN = ("done", "error")


def error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse({"code": code, "message": message}, status_code=status)


def word_shape(word: Word) -> dict[str, Any]:
    return {"id": word.id, "surface": word.surface, "reading": word.reading}


def relation_shape(relation: WordRelation) -> dict[str, Any]:
    return {
        "id": relation.id, "a": word_shape(relation.word_a), "b": word_shape(relation.word_b),
        "kind": relation.kind, "note": relation.note, "confirmed": relation.edited,
    }


def example_shape(example: Example) -> dict[str, Any]:
    return {
        "id": example.id, "word": word_shape(example.word), "sentence": example.sentence, "reading": example.reading,
        "korean": example.korean, "form": example.form, "unsure": example.unsure, "confirmed": example.edited,
    }


@router.get("/imports/{id}/to-confirm", response_model=None)
def to_confirm(id: int, session: DatabaseSession):
    run = session.get(Run, id)
    if run is None:
        return error(404, "not_found", "그런 넣기가 없습니다")
    state, _ = import_queue.status(session, run)
    if state not in SHOWN:
        return error(409, "conflict", "넣기가 끝난 뒤에 확정할 수 있습니다")
    queries = result_queries(session, run)
    fixes = session.scalars(queries["fix"].where(Fix.status == review.OPEN)).all()
    return {
        "fixes": [fix_shape(session, fix) for fix in fixes],
        "relations": [relation_shape(relation) for relation in session.scalars(queries["relation"])],
        "examples": [example_shape(example) for example in session.scalars(queries["example"])],
    }


def agent_relation(session: Session, id: int) -> WordRelation | JSONResponse:
    relation = session.get(WordRelation, id)
    if relation is None or relation.created_by != "에이전트":
        return error(404, "not_found", "그런 관련어가 없습니다")
    return relation


def agent_example(session: Session, id: int) -> Example | JSONResponse:
    example = session.get(Example, id)
    if example is None or example.written_by != "에이전트":
        return error(404, "not_found", "그런 예문이 없습니다")
    return example


@router.post("/relations/{id}/confirm", response_model=None)
def confirm_relation(id: int, session: DatabaseSession):
    relation = agent_relation(session, id)
    if isinstance(relation, JSONResponse):
        return relation
    relation.edited = True
    session.commit()
    return relation_shape(relation)


@router.delete("/relations/{id}", status_code=204, response_model=None)
def delete_relation(id: int, session: DatabaseSession):
    relation = agent_relation(session, id)
    if isinstance(relation, JSONResponse):
        return relation
    session.delete(relation)
    session.commit()


@router.post("/examples/{id}/confirm", response_model=None)
def confirm_example(id: int, session: DatabaseSession):
    example = agent_example(session, id)
    if isinstance(example, JSONResponse):
        return example
    example.edited = True
    session.commit()
    return example_shape(example)


@router.delete("/examples/{id}", status_code=204, response_model=None)
def delete_example(id: int, session: DatabaseSession):
    example = agent_example(session, id)
    if isinstance(example, JSONResponse):
        return example
    session.delete(example)
    session.commit()

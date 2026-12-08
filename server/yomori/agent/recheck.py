"""관련 단어 다시 보기 `recheck_relations`의 모양 검사와 결과 넣기. 지시문은 `recheck_prompt.py`에 있다.

입력과 출력의 모양은 `specs/agent-prompts.md`의 `recheck_relations`에 있다.
`kinds.py`가 이 파일을 불러오면 `HANDLERS`에 스스로 등록한다.

지운 짝은 따로 적어 두지 않는다. 지운 관계의 입력과 판정은 이 작업의 줄(`input`, `output`)에 남는다.
"""
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from yomori import values
from yomori.agent.kinds import HANDLERS, Handler, expect, expect_keys, expect_list, is_ref
from yomori.agent.relate import storable
from yomori.importer.recheck import KIND
from yomori.models import Task, WordRelation

VERDICTS = ("남김", "바꿈", "지움")


def check(task: Task, output: Any) -> None:
    kinds = values.WORD_RELATION_KIND
    expect_keys(output, {"pairs"}, "출력")
    expect_list(output["pairs"], "pairs")
    rows = task.input["pairs"]
    seen = set()
    for index, answer in enumerate(output["pairs"], 1):
        where = f"pairs의 {index}번째"
        expect(isinstance(answer, dict), f"{where}: 객체가 아니다")
        # 남김과 지움에서 kind를, 유의가 아닌 짝에서 note를 빼먹는 일이 있다. 빈 것으로 본다.
        expect_keys({"kind": "", "note": "", **answer}, {"ref", "verdict", "kind", "note", "reason"}, where)
        expect(is_ref(answer["ref"], len(rows)), f"{where}: ref가 입력에 없다")
        expect(answer["ref"] not in seen, f"{where}: ref {answer['ref']}이 두 번 나온다")
        seen.add(answer["ref"])
        expect(storable(answer["verdict"]) and answer["verdict"] in VERDICTS, f"{where}: verdict는 {', '.join(VERDICTS)} 가운데 하나다")
        kind = answer.get("kind", "")
        expect(storable(kind), f"{where}: kind가 글이 아니다")
        if answer["verdict"] == "바꿈":
            expect(kind in kinds, f"{where}: 바꿈이면 kind는 {', '.join(kinds)} 가운데 하나다")
        expect(storable(answer.get("note", "")), f"{where}: note가 글이 아니다")
        expect(storable(answer["reason"]), f"{where}: reason이 글이 아니다")
    expect(len(seen) == len(rows), "pairs: 입력의 짝이 모두 있지 않다")


def unchanged(relation: WordRelation, row: dict[str, Any]) -> bool:
    """작업을 올린 때와 같은 관계인가. 내가 만들었거나 고친 관계, 그 사이에 종류가 바뀐 관계는 건드리지 않는다."""
    return (
        relation.created_by == "에이전트" and not relation.edited and relation.kind == row["kind"]
        and (relation.word_a.surface, relation.word_b.surface) == (row["a"]["surface"], row["b"]["surface"])
    )


def apply(session: Session, task: Task, output: Any) -> None:
    ids = (task.target or {}).get("relation", [])
    rows = task.input["pairs"]
    found = {
        relation.id: relation
        for relation in session.scalars(select(WordRelation).where(WordRelation.id.in_(ids)))
    } if ids else {}
    for answer in output["pairs"]:
        row = rows[answer["ref"] - 1]
        relation = found.get(ids[answer["ref"] - 1])
        if relation is None or not unchanged(relation, row):
            continue
        if answer["verdict"] == "지움":
            session.delete(relation)
        else:
            change(session, relation, answer)
        # 한 짝에 줄이 둘인 일이 있다(합친 단어). 뒤의 짝이 이 줄의 지움과 바꿈을 보도록 내보낸다.
        session.flush()


def change(session: Session, relation: WordRelation, answer: dict[str, Any]) -> None:
    kind = answer["kind"] if answer["verdict"] == "바꿈" else relation.kind
    if kind != relation.kind:
        # 같은 짝에 그 종류의 관계가 이미 있다. 줄을 둘로 만들지 않고 그대로 둔다.
        if session.scalar(select(WordRelation.id).where(
            WordRelation.word_a_id == relation.word_a_id, WordRelation.word_b_id == relation.word_b_id,
            WordRelation.kind == kind,
        )) is not None:
            return
        relation.kind = kind
        # 차이는 유의에만 적는다. 유의가 아니게 된 관계는 차이를 지운다.
        if kind != "유의":
            relation.note = None
    # 이미 적힌 차이는 그대로 두고 빈 것만 채운다.
    if kind == "유의" and not relation.note:
        relation.note = " ".join(answer.get("note", "").split()) or None


HANDLERS[KIND] = Handler(check, apply)

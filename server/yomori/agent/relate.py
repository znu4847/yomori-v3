"""`relate`의 모양 검사와 결과 넣기. 입력과 출력의 모양은 명세 "에이전트 지시문"의 `relate`에 있다.

`kinds.py`가 이 파일을 가져다 `HANDLERS`에 올린다. 그래서 이 파일은 `kinds.py`의 도우미를 함수 안에서 가져온다.
"""
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from yomori import outside, values
from yomori.importer.readings import hiragana
from yomori.models import Task, Word, WordRelation

# others는 셋까지만 받는다. 더 온 것은 버린다.
OTHERS_LIMIT = 3


def storable(value: Any) -> bool:
    """데이터베이스에 넣을 수 있는 글인가. 짝 없는 서러게이트가 든 글은 넣다가 오류가 난다."""
    if not isinstance(value, str):
        return False
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def check_relate(task: Task, output: Any) -> None:
    from yomori.agent.kinds import expect, expect_keys, expect_list, is_ref

    kinds = values.WORD_RELATION_KIND
    expect_keys(output, {"words"}, "출력")
    expect_list(output["words"], "words")
    rows = task.input["words"]
    seen = set()
    for index, answer in enumerate(output["words"], 1):
        where = f"words의 {index}번째"
        expect_keys(answer, {"ref", "relations", "others"}, where)
        expect(is_ref(answer["ref"], len(rows)), f"{where}: ref가 입력에 없다")
        expect(answer["ref"] not in seen, f"{where}: ref {answer['ref']}이 두 번 나온다")
        seen.add(answer["ref"])
        expect_list(answer["relations"], f"{where}의 relations")
        expect_list(answer["others"], f"{where}의 others")
        picked = set()
        for relation in answer["relations"]:
            # 동의와 반의에서 note를 빼먹는 일이 있다. 빈 것으로 본다. 다시 시키면 묶음 전체의 토큰을 또 쓴다.
            expect(isinstance(relation, dict), f"{where}의 relations: 객체가 아니다")
            expect_keys({"note": "", **relation}, {"id", "kind", "note"}, f"{where}의 relations")
            other = relation["id"]
            expect(type(other) is int, f"{where}: id가 정수가 아니다")
            expect(other not in picked, f"{where}: id {other}가 두 번 나온다")
            picked.add(other)
            expect(storable(relation["kind"]) and relation["kind"] in kinds, f"{where}: kind는 {', '.join(kinds)} 가운데 하나다")
            expect(storable(relation.get("note", "")), f"{where}: note가 글이 아니다")
        for other in answer["others"]:
            expect_keys(other, {"surface", "reading", "kind"}, f"{where}의 others")
            expect(storable(other["surface"]) and other["surface"].strip() != "", f"{where}: others의 surface가 비어 있다")
            expect(storable(other["reading"]), f"{where}: others의 reading이 글이 아니다")
            expect(storable(other["kind"]) and other["kind"] in kinds, f"{where}: kind는 {', '.join(kinds)} 가운데 하나다")
    expect(len(seen) == len(rows), "words: 입력의 단어가 모두 있지 않다")


def link(session: Session, one: int, other: int, kind: str, note: str | None, *, judged: bool) -> None:
    """두 단어를 잇는다. 짝 하나에 관계 하나다.

    이미 이어진 짝은 후보를 보고 판단한 것(`judged`)일 때만 종류와 차이를 새로 적는다.
    내가 만들었거나 고친 관계(`edited`)는 건드리지 않는다.
    """
    a, b = sorted((one, other))
    existing = list(session.scalars(
        select(WordRelation).where(WordRelation.word_a_id == a, WordRelation.word_b_id == b).order_by(WordRelation.id)
    ))
    if not existing:
        session.add(WordRelation(word_a_id=a, word_b_id=b, kind=kind, note=note, created_by="에이전트"))
    elif judged and len(existing) == 1 and existing[0].created_by == "에이전트" and not existing[0].edited:
        existing[0].kind, existing[0].note = kind, note
    # 앱의 세션은 저절로 내보내지 않는다. 같은 답의 뒤쪽이 이 줄을 보도록 내보낸다.
    session.flush()


def apply_relate(session: Session, task: Task, output: Any) -> None:
    from yomori.agent.kinds import target_words

    words = target_words(session, task)
    rows = task.input["words"]
    named = {other["surface"].strip() for answer in output["words"] for other in answer["others"][:OTHERS_LIMIT]}
    by_name: dict[tuple[str, str], int] = {
        (word.surface, hiragana(word.reading)): word.id
        for word in session.scalars(select(Word).where(Word.surface.in_(named)).order_by(Word.id.desc()))
    } if named else {}
    # 그 단어의 후보에 없는 id는 조회에도 넣지 않는다. 터무니없이 큰 수가 와도 버려질 뿐이다.
    picked = {
        relation["id"] for answer in output["words"] for relation in answer["relations"]
        if relation["id"] in {candidate["id"] for candidate in rows[answer["ref"] - 1]["candidates"]}
    }
    alive = set(session.scalars(select(Word.id).where(Word.id.in_(picked)))) if picked else set()

    for answer in output["words"]:
        word = words[answer["ref"] - 1]
        if word is None:
            continue
        # 그 단어의 후보에 없는 id는 버린다. 묶음의 뒤의 단어를 미리 대는 일이 있고, 그 짝은 뒤의 단어의 줄에서 다시 온다.
        candidates = {candidate["id"] for candidate in rows[answer["ref"] - 1]["candidates"]}
        for relation in answer["relations"]:
            if relation["id"] not in candidates or relation["id"] not in alive:
                continue
            # 차이는 유의에만 적는다.
            note = " ".join(relation.get("note", "").split()) if relation["kind"] == "유의" else ""
            link(session, word.id, relation["id"], relation["kind"], note or None, judged=True)
        for other in answer["others"][:OTHERS_LIMIT]:
            # 후보였던 단어는 relations에서 이미 판단했다. 고르지 않은 것을 여기서 잇지 않는다.
            other_id = by_name.get((other["surface"].strip(), hiragana(other["reading"].strip())))
            if other_id is not None and other_id in candidates:
                continue
            # 단어장에 같은 표기와 읽기의 단어가 있으면 잇고, 없으면 "단어장에 없는 말"로 그 단어에 남긴다
            # (명세 "화면/v3 단어 상세"). 읽기가 비어 있으면 남기지 않는다(넣을 수 없다)
            if other["reading"].strip():
                outside.keep(session, word, other["surface"], other["reading"], other["kind"],
                             source="에이전트", run_id=task.run_id)

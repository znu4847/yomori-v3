"""관련 단어 다시 보기 `recheck_relations` 작업의 입력을 만들고 올린다.

입력과 출력의 모양은 `specs/agent-prompts.md`의 `recheck_relations`에 있다.

    python -m yomori.importer.recheck [--batch 30]
    python -m yomori.importer.recheck --enqueue

기본은 올릴 작업의 수와 어림 토큰을 보여 줄 뿐이고 아무것도 고치지 않는다. `--enqueue`를 주면 큐에 올린다.
대상은 에이전트가 만들고 내가 고치지 않은 관계 가운데 다시 본 적이 없는 것이다.
대기 중이거나 받아 갔거나 끝난 `recheck_relations`가 이미 본 관계는 다시 올리지 않는다. 실패한 작업의 관계는 다시 올린다.
"""
import argparse
from collections import Counter
from itertools import batched
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from yomori.api.shapes import word_glosses
from yomori.models import Task, Word, WordRelation

KIND = "recheck_relations"
# 한 작업에 묶는 짝의 수
RECHECK_BATCH = 30
# 다시 본 것으로 치는 작업의 상태. 실패한 작업이 보던 관계는 다시 올린다.
ASKED_STATUSES = ("대기", "진행 중", "끝남")

# 어림 토큰. 2026-12-01에 사본에서 실제 Hermes(gpt-5.6-luna, 추론 medium)로 30짝 묶음 셋을 돌려 잰 값이다.
# 9,829, 8,758, 10,489 토큰이었다(평균 9,692). 호출마다 늘 실리는 것(Hermes의 글 2,500과 지시문)과 짝마다의 입력, 답, 추론이다.
TOKENS_PER_TASK = 3500
TOKENS_PER_PAIR = 220


def asked_relations(session: Session) -> set[int]:
    asked: set[int] = set()
    for target in session.scalars(select(Task.target).where(Task.kind == KIND, Task.status.in_(ASKED_STATUSES))):
        asked.update((target or {}).get("relation", []))
    return asked


def waiting_relations(session: Session) -> list[WordRelation]:
    """다시 볼 관계. id의 차례다."""
    asked = asked_relations(session)
    return [
        relation for relation in session.scalars(
            select(WordRelation).where(WordRelation.created_by == "에이전트", WordRelation.edited.is_(False))
            .order_by(WordRelation.id)
        ) if relation.id not in asked
    ]


def word_row(word: Word, glosses: list[str]) -> dict[str, Any]:
    return {"surface": word.surface, "reading": word.reading, "glosses": glosses, "pos": word.pos}


def recheck_batches(
    session: Session, relations: list[WordRelation], size: int = RECHECK_BATCH,
) -> list[tuple[list[int], dict[str, Any]]]:
    """올릴 작업의 (대상 관계, 입력) 목록. `target`의 `relation` 차례가 `ref`의 차례다."""
    word_ids = {word_id for relation in relations for word_id in (relation.word_a_id, relation.word_b_id)}
    glosses = word_glosses(session, list(word_ids))
    words = {word.id: word for word in session.scalars(select(Word).where(Word.id.in_(word_ids)))} if word_ids else {}

    def row(relation: WordRelation) -> dict[str, Any]:
        return {
            "kind": relation.kind, "note": relation.note or "",
            **{side: word_row(words[word_id], [line.gloss for line in glosses.get(word_id, ())])
               for side, word_id in (("a", relation.word_a_id), ("b", relation.word_b_id))},
        }

    return [
        ([relation.id for relation in group], {"pairs": [{"ref": ref, **row(relation)} for ref, relation in enumerate(group, 1)]})
        for group in batched(relations, size)
    ]


def enqueue_recheck(session: Session, size: int = RECHECK_BATCH) -> list[Task]:
    tasks = [
        Task(kind=KIND, input=payload, target={"relation": ids}, status="대기", origin="넣기")
        for ids, payload in recheck_batches(session, waiting_relations(session), size)
    ]
    session.add_all(tasks)
    session.flush()
    return tasks


def estimate_tokens(tasks: int, pairs: int) -> int:
    return TOKENS_PER_TASK * tasks + TOKENS_PER_PAIR * pairs


def main() -> None:
    from yomori.db import make_engine

    parser = argparse.ArgumentParser(
        description="recheck_relations 작업의 수와 어림 토큰을 잰다. --enqueue를 주어야 큐에 올린다",
    )
    parser.add_argument("--batch", type=int, default=RECHECK_BATCH, help="한 작업에 묶는 짝의 수")
    parser.add_argument("--enqueue", action="store_true", help="잰 것을 큐에 올린다")
    args = parser.parse_args()
    engine = make_engine()
    try:
        with Session(engine) as session:
            relations = waiting_relations(session)
            tasks = -(-len(relations) // args.batch)
            by_kind = Counter(relation.kind for relation in relations)
            print(f"다시 볼 관계 {len(relations)}개 " + ", ".join(f"{kind} {count}" for kind, count in sorted(by_kind.items())))
            print(f"빈 note인 유의 {sum(1 for relation in relations if relation.kind == '유의' and not relation.note)}개")
            print(f"작업 {tasks}개(묶음 {args.batch}), 어림 {estimate_tokens(tasks, len(relations)):,} 토큰")
            if args.enqueue and relations:
                queued = enqueue_recheck(session, args.batch)
                session.commit()
                print(f"작업 {len(queued)}개를 올렸다(#{queued[0].id}~#{queued[-1].id})")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()

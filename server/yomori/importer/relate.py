"""관련 단어의 후보 모으기와 `relate` 작업 올리기. 명세 "워크플로"의 7단계.

후보는 코드가 모으고 판단은 에이전트가 한다. 입력의 모양은 명세 "에이전트 지시문"의 `relate`에 있다.

    python -m yomori.importer.relate [--candidates 12] [--batch 20]

지금의 단어장을 처음 넣는다고 치고 후보의 수와 작업의 수, 어림 토큰을 보여 준다. 아무것도 고치지 않는다.
"""
import argparse
import json
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from itertools import batched
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from yomori.config import get_settings
from yomori.importer.report import ImportReport
from yomori.importer.tasks import ACTIVE_STATUSES, close_finished_runs, number_words, prune_words, word_input
from yomori.importer.words import ImportedWord
from yomori.jmdict.lookup import open_dictionary
from yomori.jmdict.refs import links
from yomori.models import Intake, Run, Task, Word, WordCategory, WordGloss, WordKanji, WordRelation

# 단어 하나에 딸려 보내는 후보의 위. 사전, 뜻, 카테고리, 한자의 차례로 채운다.
RELATE_CANDIDATES = 12
# 한 작업에 묶는 단어의 수
RELATE_BATCH = 20
# 사전은 사전(JMdict)이 참조나 반의어로 가리키는 단어다(`yomori.jmdict.refs`). 잇지는 않고 후보로만 준다
WHY = ("사전", "뜻", "카테고리", "한자")
# 품사를 견줄 때 치지 않는 이름. 명사에도 동사에도 붙어서, 이것만 같아서는 같은 품사가 아니다.
POS_ATTRIBUTES = {"する동사", "타동사", "자동사"}
# 화면 입력의 단계가 아직 남은 줄의 상태. 그런 단어는 뜻이나 카테고리가 덜 들어와 있다.
STEPPING = ("진행 중", "대기", "불가")

# 어림 토큰. 2026-11-29에 실제 Hermes(gpt-5.6-luna, 추론 medium)로 20개 묶음 다섯을 돌려 잰 값이다.
# 호출마다 늘 실리는 것(Hermes의 글 2,500과 지시문), 입력의 글자, 단어마다의 답과 추론이다.
TOKENS_PER_TASK = 3200
TOKENS_PER_CHAR = 0.49
TOKENS_PER_WORD = 120


def main_pos(pos: str | None) -> frozenset[str]:
    return frozenset(name for name in (pos or "").split(", ") if name and name not in POS_ATTRIBUTES)


@dataclass
class Vocabulary:
    """후보를 찾는 데 쓰는 단어장 전체. 넣기 한 번에 한 번만 읽는다."""
    words: dict[int, Word]
    glosses: dict[int, list[str]] = field(default_factory=lambda: defaultdict(list))
    keys: dict[int, set[str]] = field(default_factory=lambda: defaultdict(set))
    categories: dict[int, set[int]] = field(default_factory=lambda: defaultdict(set))
    kanji: dict[int, set[int]] = field(default_factory=lambda: defaultdict(set))
    by_key: dict[str, set[int]] = field(default_factory=lambda: defaultdict(set))
    by_category: dict[int, set[int]] = field(default_factory=lambda: defaultdict(set))
    by_kanji: dict[int, set[int]] = field(default_factory=lambda: defaultdict(set))
    # 사전이 참조나 반의어로 잇는 단어장의 단어(양쪽으로 든다)
    dictionary: dict[int, set[int]] = field(default_factory=lambda: defaultdict(set))
    # 이미 이어졌거나, 대기 중이거나 받아 간 작업이 보고 있는 짝. 작은 id가 앞이다.
    seen: set[tuple[int, int]] = field(default_factory=set)
    # 화면에서 넣어 단계를 지나는 중인 단어. 남의 후보로 넣지 않는다. 그 짝은 그 단어의 관련 단어 단계가 본다.
    stepping: set[int] = field(default_factory=set)


def pair(one: int, other: int) -> tuple[int, int]:
    return (one, other) if one < other else (other, one)


def active_relate_tasks(session: Session, *statuses: str) -> list[Task]:
    return list(session.scalars(
        select(Task).where(Task.kind == "relate", Task.status.in_(statuses or ACTIVE_STATUSES)).order_by(Task.id)
    ))


def dictionary_links(words: dict[int, Word]) -> dict[int, set[int]]:
    """사전이 잇는 단어장의 단어끼리의 짝. 사전이 없거나 참조가 없는 옛 사본이면 비어 있다."""
    if not get_settings().dictionary_path.is_file():
        return {}
    with open_dictionary() as connection:
        return links(connection, ((word.id, word.surface, word.reading) for word in words.values()))


def load_vocabulary(session: Session) -> Vocabulary:
    vocabulary = Vocabulary({word.id: word for word in session.scalars(select(Word))})
    for word_id, gloss, key in session.execute(
        select(WordGloss.word_id, WordGloss.gloss, WordGloss.gloss_key).order_by(WordGloss.position, WordGloss.id)
    ):
        vocabulary.glosses[word_id].append(gloss)
        vocabulary.keys[word_id].add(key)
        vocabulary.by_key[key].add(word_id)
    for word_id, category_id in session.execute(select(WordCategory.word_id, WordCategory.category_id)):
        vocabulary.categories[word_id].add(category_id)
        vocabulary.by_category[category_id].add(word_id)
    for word_id, kanji_id in session.execute(select(WordKanji.word_id, WordKanji.kanji_id)):
        vocabulary.kanji[word_id].add(kanji_id)
        vocabulary.by_kanji[kanji_id].add(word_id)
    vocabulary.seen.update(tuple(row) for row in session.execute(select(WordRelation.word_a_id, WordRelation.word_b_id)))
    for task in active_relate_tasks(session):
        for word_id, row in zip(task.target["word"], task.input["words"]):
            vocabulary.seen.update(pair(word_id, candidate["id"]) for candidate in row["candidates"])
    vocabulary.dictionary.update(dictionary_links(vocabulary.words))
    vocabulary.stepping.update(session.scalars(
        select(Intake.word_id).where(Intake.word_id.is_not(None), Intake.status.in_(STEPPING))
    ))
    return vocabulary


def shared(word_id: int, own: dict[int, set], index: dict[Any, set[int]]) -> Counter[int]:
    """겹치는 것(뜻, 카테고리, 한자)이 있는 다른 단어와, 겹치는 수."""
    counts: Counter[int] = Counter()
    for key in own.get(word_id, ()):
        counts.update(index[key])
    del counts[word_id]
    return counts


def find_candidates(
    vocabulary: Vocabulary, word_id: int, queued: set[int], limit: int = RELATE_CANDIDATES,
    *, earlier_only: bool = False,
) -> list[tuple[int, str]]:
    """단어 하나의 후보. (후보의 id, 뽑힌 까닭)을 사전, 뜻, 카테고리, 한자의 차례로 `limit`개까지 낸다.

    짝은 한 번만 본다. 이번에 함께 올리는 단어(`queued`)끼리는 뒤에 들어온 쪽의 후보에만 앞의 단어가 든다.
    이미 이어진 짝과 다른 작업이 보고 있는 짝은 넣지 않는다.
    `earlier_only`이면 자기보다 먼저 들어온 단어만 후보다. 뒤에 들어온 단어와의 짝은 그 단어의 몫이다.
    """
    word = vocabulary.words[word_id]
    pos = main_pos(word.pos)
    found: dict[int, str] = {}
    tiers = (
        Counter(vocabulary.dictionary.get(word_id, ())),
        shared(word_id, vocabulary.keys, vocabulary.by_key),
        shared(word_id, vocabulary.categories, vocabulary.by_category),
        shared(word_id, vocabulary.kanji, vocabulary.by_kanji),
    )
    for why, counts in zip(WHY, tiers):
        # 많이 겹치는 것부터, 같으면 품사의 글이 같은 것부터, 그다음은 먼저 들어온 것부터다.
        ranked = sorted(counts, key=lambda other: (
            -counts[other], vocabulary.words[other].pos != word.pos, other,
        ))
        for other in ranked:
            if len(found) == limit:
                return list(found.items())
            if other in found or other in vocabulary.stepping or pair(word_id, other) in vocabulary.seen:
                continue
            if other > word_id and (earlier_only or other in queued):
                continue
            # 같은 한자뿐인 후보는 품사가 같을 때만 넣는다.
            if why == "한자" and not pos & main_pos(vocabulary.words[other].pos):
                continue
            found[other] = why
    return list(found.items())


def relate_row(vocabulary: Vocabulary, word_id: int, candidates: list[tuple[int, str]]) -> dict[str, Any]:
    word = vocabulary.words[word_id]
    return {
        **word_input(word), "glosses": vocabulary.glosses.get(word_id, []), "pos": word.pos,
        "candidates": [{
            "id": other, **word_input(vocabulary.words[other]),
            "glosses": vocabulary.glosses.get(other, []), "why": why,
        } for other, why in candidates],
    }


def relate_batches(
    vocabulary: Vocabulary, word_ids: list[int], limit: int = RELATE_CANDIDATES, size: int = RELATE_BATCH,
    *, earlier_only: frozenset[int] | set[int] = frozenset(),
) -> list[tuple[list[int], dict[str, Any]]]:
    """올릴 작업의 (대상 단어, 입력) 목록. 후보가 없는 단어는 올리지 않는다.

    `earlier_only`의 단어는 자기보다 먼저 들어온 단어만 후보로 본다.
    """
    queued = set(word_ids)
    rows = []
    for word_id in sorted(queued):
        candidates = find_candidates(vocabulary, word_id, queued, limit, earlier_only=word_id in earlier_only)
        if candidates:
            rows.append((word_id, relate_row(vocabulary, word_id, candidates)))
    return [
        ([word_id for word_id, _ in group], {"words": number_words([row for _, row in group])})
        for group in batched(rows, size)
    ]


def refresh_pending(session: Session, changed: set[int]) -> None:
    """대기 중인 `relate`를 지금의 노트에 맞춘다.

    바뀐 단어는 묶음에서 뺀다(새 묶음으로 다시 올린다). 다른 단어의 후보로 든 곳에서는 뜻만 새로 적는다.
    """
    deleted = False
    glosses: dict[int, list[str]] = {}
    for task in active_relate_tasks(session, "대기"):
        # 화면 입력이 올린 작업은 줄이지 않는다. 지우면 그 단어의 단계가 넘어가지 못한다.
        if task.origin == "넣기" and not prune_words(task, changed):
            session.delete(task)
            deleted = True
            continue
        stale = {
            candidate["id"] for row in task.input["words"] for candidate in row["candidates"]
        } & changed
        if not stale:
            continue
        for word_id in stale - set(glosses):
            glosses[word_id] = list(session.scalars(
                select(WordGloss.gloss).where(WordGloss.word_id == word_id).order_by(WordGloss.position, WordGloss.id)
            ))
        task.input = {**task.input, "words": [{**row, "candidates": [
            {**candidate, "glosses": glosses[candidate["id"]]} if candidate["id"] in stale else candidate
            for candidate in row["candidates"]
        ]} for row in task.input["words"]]}
    session.flush()
    if deleted:
        close_finished_runs(session)


def enqueue_relate(
    session: Session, run: Run, words: list[Word], changed: list[ImportedWord], report: ImportReport,
) -> None:
    """노트의 단어 가운데 바뀐 단어와, `relate` 작업의 대상이 된 적이 없는 단어에 작업을 올린다.

    뒤의 것은 이 단계가 생기기 전에 넣은 단어장과, 넣을 때 후보가 없던 단어를 위한 것이다.
    처음 넣을 때처럼 자기보다 먼저 들어온 단어만 후보로 본다. 뒤에 들어온 단어와의 짝은 그 단어가 들어올 때 보았다.
    """
    report.tasks.setdefault("relate", 0)
    session.flush()
    changed_ids = {item.word.id for item in changed}
    if changed_ids:
        refresh_pending(session, changed_ids)
    asked: set[int] = set()
    for target in session.scalars(select(Task.target).where(Task.kind == "relate")):
        asked.update((target or {}).get("word", []))
    late = {word.id for word in words} - asked - changed_ids
    if not changed_ids and not late:
        return
    vocabulary = load_vocabulary(session)
    for ids, payload in relate_batches(vocabulary, [*changed_ids, *late], earlier_only=late):
        session.add(Task(kind="relate", input=payload, target={"word": ids}, status="대기", origin="넣기", run=run))
        report.tasks["relate"] += 1
        for word_id in ids:
            vocabulary.words[word_id].agent_done = False


def estimate_tokens(payloads: list[dict[str, Any]]) -> int:
    chars = sum(len(json.dumps(payload, ensure_ascii=False, separators=(",", ":"))) for payload in payloads)
    words = sum(len(payload["words"]) for payload in payloads)
    return round(TOKENS_PER_TASK * len(payloads) + TOKENS_PER_CHAR * chars + TOKENS_PER_WORD * words)


def measure(session: Session, limit: int, size: int) -> dict[str, Any]:
    vocabulary = load_vocabulary(session)
    vocabulary.seen.clear()
    batches = relate_batches(vocabulary, list(vocabulary.words), limit, size)
    rows = [row for _, payload in batches for row in payload["words"]]
    counts = sorted(len(row["candidates"]) for row in rows)
    return {
        "words": len(vocabulary.words),
        "queued_words": len(rows),
        "candidates": sum(counts),
        "by_why": dict(Counter(candidate["why"] for row in rows for candidate in row["candidates"])),
        "full": sum(1 for count in counts if count == limit),
        "median": counts[len(counts) // 2] if counts else 0,
        "tasks": len(batches),
        "tokens": estimate_tokens([payload for _, payload in batches]),
    }


def main() -> None:
    from yomori.db import make_engine

    parser = argparse.ArgumentParser(description="relate 작업의 수와 어림 토큰을 잰다. 아무것도 고치지 않는다")
    parser.add_argument("--candidates", type=int, default=RELATE_CANDIDATES, help="단어 하나의 후보의 위")
    parser.add_argument("--batch", type=int, default=RELATE_BATCH, help="한 작업에 묶는 단어의 수")
    args = parser.parse_args()
    engine = make_engine()
    try:
        with Session(engine) as session:
            result = measure(session, args.candidates, args.batch)
    finally:
        engine.dispose()
    print(f"단어 {result['words']}개 가운데 후보가 있는 단어 {result['queued_words']}개")
    print(f"후보 {result['candidates']}줄 " + ", ".join(f"{why} {result['by_why'].get(why, 0)}" for why in WHY))
    print(f"단어마다 후보의 가운데 값 {result['median']}, 위({args.candidates})에 닿은 단어 {result['full']}개")
    print(f"작업 {result['tasks']}개(묶음 {args.batch}), 어림 {result['tokens']:,} 토큰")


if __name__ == "__main__":
    main()

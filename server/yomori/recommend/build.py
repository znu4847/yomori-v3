"""추천받기. 씨앗을 읽고, 에이전트에게 줄 입력을 만들고, 작업을 큐에 올린다.

`specs/api.md`의 "추천"과 `specs/agent-prompts.md`의 `recommend`를 따른다.
"""
import random
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from yomori.importer.tasks import ACTIVE_STATUSES
from yomori.models import Category, Recommendation, RecommendationItem, Task, Word, WordCategory, WordGloss

SEED_KINDS = ("word", "category")
# 한 번에 고를 수 있는 씨앗의 수
MAX_SEEDS = 5
# 카테고리 씨앗에 딸려 보내는 그 카테고리의 단어 수. 더 많으면 고를 때마다 섞어서 뽑는다.
CATEGORY_WORDS = 10
# 같은 씨앗으로 전에 받은 추천을 이만큼까지 싣는다. 최근의 것부터다.
EXCLUDE_LIMIT = 80
SEED_TEXT = re.compile(r"(word|category):([1-9][0-9]{0,17})")


class Invalid(ValueError):
    """씨앗의 형식이 맞지 않는다. 400으로 답한다."""


class Missing(LookupError):
    """씨앗의 단어나 카테고리가 없다. 404로 답한다."""


@dataclass(frozen=True)
class Seed:
    kind: str
    id: int


def seed_key(seeds: list[Seed]) -> str:
    """고른 차례와 상관없이 같은 씨앗이면 같은 글이다. `category:3,word:950`"""
    return ",".join(f"{seed.kind}:{seed.id}" for seed in sorted(seeds, key=lambda seed: (seed.kind, seed.id)))


def checked(seeds: list[Seed]) -> list[Seed]:
    if not seeds:
        raise Invalid("씨앗이 없다")
    if len(seeds) > MAX_SEEDS:
        raise Invalid(f"씨앗은 {MAX_SEEDS}개까지다")
    if len(set(seeds)) != len(seeds):
        raise Invalid("같은 씨앗이 두 번 있다")
    return seeds


def read_body(body: Any) -> list[Seed]:
    """`POST /api/recommendations`의 `{"seeds": [{"kind": "word", "id": 950}]}`"""
    if not isinstance(body, dict) or not isinstance(body.get("seeds"), list):
        raise Invalid("seeds는 씨앗의 목록이다")
    seeds = []
    for seed in body["seeds"]:
        if not (isinstance(seed, dict) and set(seed) == {"kind", "id"} and seed["kind"] in SEED_KINDS
                and type(seed["id"]) is int and 0 < seed["id"] < 2 ** 63):
            raise Invalid('씨앗은 {"kind": "word" 또는 "category", "id": 숫자}다')
        seeds.append(Seed(seed["kind"], seed["id"]))
    return checked(seeds)


def read_query(text: str) -> list[Seed]:
    """`GET /api/recommendations?seeds=word:950,category:3`"""
    seeds = []
    for part in text.split(","):
        match = SEED_TEXT.fullmatch(part.strip())
        if match is None:
            raise Invalid("seeds는 word:숫자, category:숫자를 쉼표로 이은 것이다")
        seeds.append(Seed(match[1], int(match[2])))
    return checked(seeds)


def load_seeds(session: Session, seeds: list[Seed]) -> list[Word | Category]:
    """씨앗마다 그 단어나 카테고리. 하나라도 없으면 `Missing`이다."""
    found = []
    for seed in seeds:
        row = session.get(Word if seed.kind == "word" else Category, seed.id)
        if row is None:
            raise Missing("없는 단어다" if seed.kind == "word" else "없는 카테고리다")
        found.append(row)
    return found


def label(row: Word | Category) -> str:
    return row.surface if isinstance(row, Word) else row.name


def glosses_of(session: Session, word_ids: list[int]) -> dict[int, list[str]]:
    result: dict[int, list[str]] = {word_id: [] for word_id in word_ids}
    rows = session.execute(select(WordGloss.word_id, WordGloss.gloss).where(
        WordGloss.word_id.in_(word_ids),
    ).order_by(WordGloss.word_id, WordGloss.position, WordGloss.id))
    for word_id, gloss in rows:
        result[word_id].append(gloss)
    return result


def category_words(session: Session, category: Category, exclude: set[int]) -> list[Word]:
    words = list(session.scalars(select(Word).join(WordCategory, WordCategory.word_id == Word.id).where(
        WordCategory.category_id == category.id, Word.id.not_in(exclude),
    ).order_by(Word.id)))
    if len(words) > CATEGORY_WORDS:
        words = sorted(random.sample(words, CATEGORY_WORDS), key=lambda word: word.id)
    return words


def earlier(session: Session, key: str) -> list[Recommendation]:
    return list(session.scalars(
        select(Recommendation).where(Recommendation.seed_key == key).order_by(Recommendation.id)
    ))


def excluded(session: Session, key: str) -> list[dict[str, str]]:
    """같은 씨앗으로 전에 받은 추천. 보인 것과 걸러진 것 모두이고 최근의 것부터다."""
    result: dict[tuple[str, str], dict[str, str]] = {}
    for round_ in reversed(earlier(session, key)):
        items = session.scalars(select(RecommendationItem).where(
            RecommendationItem.recommendation_id == round_.id,
        ).order_by(RecommendationItem.position))
        pairs = [(item.surface, item.reading) for item in items]
        pairs += [(row["surface"], row["reading"]) for row in round_.dropped or ()]
        for surface, reading in pairs:
            result.setdefault((surface, reading), {"surface": surface, "reading": reading})
    return list(result.values())[:EXCLUDE_LIMIT]


def task_input(session: Session, key: str, rows: list[Word | Category]) -> dict[str, Any]:
    seed_words = [row for row in rows if isinstance(row, Word)]
    seed_ids = {word.id for word in seed_words}
    picked = {row.id: category_words(session, row, seed_ids) for row in rows if isinstance(row, Category)}
    glosses = glosses_of(session, [*seed_ids, *(word.id for words in picked.values() for word in words)])

    def word_row(word: Word) -> dict[str, Any]:
        return {"surface": word.surface, "reading": word.reading, "glosses": glosses[word.id]}

    seeds = [
        {"kind": "word", **word_row(row)} if isinstance(row, Word)
        else {"kind": "category", "name": row.name, "words": [word_row(word) for word in picked[row.id]]}
        for row in rows
    ]
    return {"seeds": seeds, "exclude": excluded(session, key)}


def waiting_round(session: Session, key: str) -> Recommendation | None:
    return session.scalar(select(Recommendation).join(Task, Task.id == Recommendation.task_id).where(
        Recommendation.seed_key == key, Task.status.in_(ACTIVE_STATUSES),
    ).order_by(Recommendation.id.desc()).limit(1))


def ask(session: Session, seeds: list[Seed], now: datetime) -> Recommendation:
    """추천을 받는 작업을 올린다. 같은 씨앗으로 기다리는 것이 있으면 또 올리지 않는다."""
    rows = load_seeds(session, seeds)
    key = seed_key(seeds)
    waiting = waiting_round(session, key)
    if waiting is not None:
        return waiting
    payload = task_input(session, key, rows)
    round_ = Recommendation(
        seed_key=key, dropped=[], created_at=now,
        seeds=[{"kind": seed.kind, "id": seed.id, "label": label(row)} for seed, row in zip(seeds, rows)],
    )
    session.add(round_)
    session.flush()
    # 화면 입력처럼 노트의 작업보다 먼저 나간다. 단어의 단계가 아니어서 화면 입력의 줄은 없다.
    round_.task = Task(
        kind="recommend", input=payload, target={"recommendation": [round_.id]}, status="대기",
        origin="화면 입력", created_at=now,
    )
    session.flush()
    return round_

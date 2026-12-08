"""`recommend`의 모양 검사와 결과 넣기. 입력과 출력의 모양은 `specs/agent-prompts.md`의 `recommend`에 있다.

추천은 단어장에 넣지 않는다. 걸러지지 않은 것을 추천의 기록에 넣을 뿐이다. 등록은 내가 하나씩 누른다
(`yomori/recommend/register.py`). 불러오면 `HANDLERS`에 스스로 등록한다.
"""
from typing import Any

from sqlalchemy import select
from sqlalchemy.engine import Connection
from sqlalchemy.orm import Session

from yomori.agent.kinds import HANDLERS, Handler, expect, expect_keys, expect_list
from yomori.agent.relate import storable
from yomori.config import get_settings
from yomori.importer.readings import hiragana
from yomori.intake.register import is_japanese
from yomori.jmdict.lookup import lookup_with_connection, open_dictionary
from yomori.models import Recommendation, RecommendationItem, Task, make_gloss_key

# 한 번에 받는 추천의 수. 더 온 것은 보지 않는다.
MAX_ITEMS = 8
# 추천 하나에 남기는 뜻의 수(공통 지시문)
MAX_GLOSSES = 3
KEYS = {"surface", "reading", "glosses", "reason"}


def check(task: Task, output: Any) -> None:
    expect_keys(output, {"items"}, "출력")
    expect_list(output["items"], "items")
    for index, item in enumerate(output["items"][:MAX_ITEMS], 1):
        where = f"items의 {index}번째"
        expect(isinstance(item, dict), f"{where}: 객체가 아니다")
        # 뜻을 빼먹은 것은 빈 것으로 본다. 그 추천만 걸러진다.
        expect(set(item) | {"glosses"} == KEYS, f"{where}: 키가 {sorted(KEYS)}이어야 한다. 받은 것은 {sorted(item)}")
        for key in ("surface", "reading", "reason"):
            expect(storable(item[key]), f"{where}: {key}가 글이 아니다")
        glosses = item.get("glosses", [])
        expect_list(glosses, f"{where}의 glosses")
        expect(all(storable(gloss) for gloss in glosses), f"{where}: glosses에 글이 아닌 것이 있다")


def tidy(text: str) -> str:
    return " ".join(text.split())


def clean_glosses(glosses: list[str]) -> list[str]:
    unique: dict[str, str] = {}
    for gloss in map(tidy, glosses):
        if gloss:
            unique.setdefault(make_gloss_key(gloss), gloss)
    return list(unique.values())[:MAX_GLOSSES]


def resolve(answer: dict[str, Any], connection: Connection, seen: set[tuple[str, str]],
            seeds: set[tuple[str, str]], shown: set[tuple[str, str]]) -> tuple[str | None, str]:
    """추천 하나를 본다. (거른 까닭, 사전의 읽기)를 돌려준다. 까닭이 None이면 보인다."""
    surface, reading = answer["surface"].strip(), answer["reading"].strip()
    if not is_japanese(surface):
        return "일본어 표기가 아니다", reading
    candidates = lookup_with_connection(surface, connection)
    if not candidates:
        return "사전에 없다", reading
    match = next((candidate for candidate in candidates if hiragana(candidate.reading) == hiragana(reading)), None)
    if match is None:
        return "읽기가 사전과 다르다(사전: " + ", ".join(candidate.reading for candidate in candidates) + ")", reading
    key = (surface, hiragana(match.reading))
    if key in seeds:
        return "씨앗이다", match.reading
    if key in seen:
        return "한 답에 두 번 나왔다", match.reading
    if key in shown:
        return "전에 보인 추천이다", match.reading
    if not clean_glosses(answer.get("glosses", [])) or not tidy(answer["reason"]):
        return "뜻이나 까닭이 비어 있다", match.reading
    return None, match.reading


def shown_before(session: Session, round_: Recommendation) -> set[tuple[str, str]]:
    rows = session.execute(select(RecommendationItem.surface, RecommendationItem.reading).join(
        Recommendation, Recommendation.id == RecommendationItem.recommendation_id,
    ).where(Recommendation.seed_key == round_.seed_key, Recommendation.id != round_.id))
    return {(surface, hiragana(reading)) for surface, reading in rows}


def apply(session: Session, task: Task, output: Any) -> None:
    ids = (task.target or {}).get("recommendation", [])
    round_ = session.get(Recommendation, ids[0]) if ids else None
    if round_ is None:
        return
    seeds = {(seed["surface"], hiragana(seed["reading"])) for seed in task.input["seeds"] if seed["kind"] == "word"}
    shown = shown_before(session, round_)
    seen: set[tuple[str, str]] = set()
    dropped, kept = [], []
    with open_dictionary(get_settings().dictionary_path) as connection:
        for answer in output["items"][:MAX_ITEMS]:
            reason, reading = resolve(answer, connection, seen, seeds, shown)
            surface = answer["surface"].strip()
            if reason is not None:
                dropped.append({"surface": surface, "reading": reading, "reason": reason})
                continue
            seen.add((surface, hiragana(reading)))
            kept.append(RecommendationItem(
                recommendation=round_, position=len(kept) + 1, surface=surface, reading=reading,
                glosses=clean_glosses(answer.get("glosses", [])), reason=tidy(answer["reason"]),
            ))
    session.add_all(kept)
    round_.dropped = dropped


HANDLERS["recommend"] = Handler(check, apply)

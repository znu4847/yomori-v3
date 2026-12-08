from collections import defaultdict
from collections.abc import Iterable
from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from yomori.api.browse import kanji_order
from yomori.api.shapes import category_items, kanji_cards, word_cards
from yomori.db import get_session
from yomori.importer.parse import GAP, gapped, without_gaps
from yomori.importer.readings import hiragana
from yomori.models import Kanji, KanjiReading, Word, WordGloss

router = APIRouter(prefix="/api")
GROUP_LIMIT = 100
EXACT, PREFIX, MIDDLE = range(3)


def _rank(query: str, texts: Iterable[str | None]) -> int | None:
    """검색어와 똑같으면 0, 앞부분이 맞으면 1, 가운데가 맞으면 2. 가나는 히라가나로 맞춰 비교한다."""
    best = None
    for text in texts:
        if not text:
            continue
        text = hiragana(text)
        if text == query:
            return EXACT
        if text.startswith(query):
            best = PREFIX
        elif best is None and query in text:
            best = MIDDLE
    return best


def _kanji(session: Session, query: str) -> tuple[list[dict], int]:
    readings = defaultdict(list)
    rows = session.execute(
        select(KanjiReading.kanji_id, KanjiReading.reading, KanjiReading.surface)
        .join(Kanji).where(Kanji.status == "등록")
    )
    for kanji_id, reading, surface in rows:
        readings[kanji_id] += (reading, surface)

    # ID 순으로 받아 두고 급으로만 다시 줄 세운다. 정렬이 안정적이라 급 안의 ID 순이 남는다.
    ranked = []
    for kanji_id, char, meaning in session.execute(
        select(Kanji.id, Kanji.char, Kanji.meaning).order_by(*kanji_order)
    ):
        rank = _rank(query, (char, meaning, *readings.get(kanji_id, ())))
        if rank is not None:
            ranked.append((rank, kanji_id))
    ranked.sort(key=lambda item: item[0])

    ids = [kanji_id for _, kanji_id in ranked[:GROUP_LIMIT]]
    found = {kanji.id: kanji for kanji in session.scalars(select(Kanji).where(Kanji.id.in_(ids)))}
    return kanji_cards(session, [found[kanji_id] for kanji_id in ids]), len(ranked)


def _words(session: Session, query: str) -> tuple[list[dict], int]:
    gap_query = gapped(query)
    glosses = defaultdict(list)
    for word_id, gloss in session.execute(select(WordGloss.word_id, WordGloss.gloss)):
        glosses[word_id].append(gloss)

    # 표기가 같은 단어는 한 칸이다. 칸의 급은 그 가운데 가장 잘 맞은 읽기의 급이고,
    # 급과 길이가 같은 칸끼리는 첫 읽기를 먼저 넣은 칸이 앞이다.
    first_id = {}
    best = {}
    for word_id, surface, reading in session.execute(
        select(Word.id, Word.surface, Word.reading).order_by(Word.id)
    ):
        first_id.setdefault(surface, word_id)
        rank = _rank(query, (surface, reading, *glosses.get(word_id, ())))
        # 표현은 빈자리(`〜`)를 뺀 표기로도 찾는다. `ざるを得ない`로 `〜ざるを得ない`가 똑같이 맞는다.
        # 물결을 `〜`로 맞춘 검색어는 표기에만 댄다. 뜻에 적은 `~`(`~할 수밖에 없다`)는 그대로 찾는다.
        if GAP in surface:
            gap_rank = _rank(gap_query, (surface, without_gaps(surface)))
            if gap_rank is not None and (rank is None or gap_rank < rank):
                rank = gap_rank
        if rank is not None and rank < best.get(surface, MIDDLE + 1):
            best[surface] = rank
    surfaces = sorted(best, key=lambda surface: (best[surface], len(surface), first_id[surface]))[:GROUP_LIMIT]

    # 검색어가 한쪽 읽기에만 맞아도 그 표기의 읽기를 모두 싣는다.
    by_surface = defaultdict(list)
    for word in session.scalars(select(Word).where(Word.surface.in_(surfaces)).order_by(Word.id)):
        by_surface[word.surface].append(word)
    words = [word for surface in surfaces for word in by_surface[surface]]
    return word_cards(session, words), len(best)


def _categories(session: Session, query: str) -> tuple[list[dict], int]:
    ranked = []
    for item in category_items(session):
        rank = _rank(query, (item["name"],))
        if rank is not None:
            ranked.append((rank, item["name"], item))
    ranked.sort(key=lambda item: item[:2])
    return [item for _, _, item in ranked[:GROUP_LIMIT]], len(ranked)


@router.get("/search")
def search(session: Annotated[Session, Depends(get_session)], q: str = ""):
    q = q.strip()
    if not q:
        return JSONResponse(status_code=400, content={"code": "invalid", "message": "검색어가 비어 있다"})

    query = hiragana(q)
    kanji, kanji_total = _kanji(session, query)
    words, word_total = _words(session, query)
    categories, category_total = _categories(session, query)
    return {
        "q": q,
        "kanji": kanji,
        "words": words,
        "categories": categories,
        "totals": {"kanji": kanji_total, "words": word_total, "categories": category_total},
    }

from collections import defaultdict
from collections.abc import Sequence

from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from yomori.models import Category, Kanji, Word, WordCategory, WordGloss, WordKanji


def category_items(session: Session) -> list[dict]:
    """카테고리마다 이름과 단어 수. 순서는 부르는 쪽이 정한다."""
    rows = session.execute(
        select(Category.id, Category.name, func.count(WordCategory.id))
        .outerjoin(WordCategory).group_by(Category.id)
    )
    return [{"id": category_id, "name": name, "word_count": word_count} for category_id, name, word_count in rows]


def word_glosses(session: Session, word_ids: Sequence[int]) -> dict[int, list[WordGloss]]:
    glosses = defaultdict(list)
    if word_ids:
        rows = session.scalars(
            select(WordGloss).where(WordGloss.word_id.in_(word_ids))
            .order_by(WordGloss.position, WordGloss.id)
        )
        for gloss in rows:
            glosses[gloss.word_id].append(gloss)
    return glosses


def word_kanji_links(session: Session, word_ids: Sequence[int]) -> dict[int, list[WordKanji]]:
    links = defaultdict(list)
    if word_ids:
        rows = session.scalars(
            select(WordKanji).options(joinedload(WordKanji.kanji))
            .where(WordKanji.word_id.in_(word_ids)).order_by(WordKanji.position)
        )
        for link in rows:
            links[link.word_id].append(link)
    return links


def word_cards(session: Session, words: Sequence[Word], *, merge: bool = True) -> list[dict]:
    if merge:
        by_surface = defaultdict(list)
        for word in words:
            by_surface[word.surface].append(word)
        groups = list(by_surface.values())
    else:
        groups = [[word] for word in words]

    first_ids = list(dict.fromkeys(group[0].id for group in groups))
    glosses = word_glosses(session, first_ids)
    links = word_kanji_links(session, first_ids)
    cards = []
    for group in groups:
        first = group[0]
        cards.append({
            "surface": first.surface,
            "readings": [{"id": word.id, "reading": word.reading} for word in group],
            "glosses": [gloss.gloss for gloss in glosses.get(first.id, ())],
            "kanji": [
                {"char": link.kanji.char, "status": link.kanji.status}
                for link in links.get(first.id, ())
            ],
            "needs_review": any(word.needs_review for word in group),
            "processing": any(not word.agent_done for word in group),
        })
    return cards


def kanji_cards(session: Session, kanji: Sequence[Kanji]) -> list[dict]:
    if not kanji:
        return []

    ids = {item.id for item in kanji}
    review_ids = set(session.scalars(
        select(WordKanji.kanji_id).join(Word)
        .where(WordKanji.kanji_id.in_(ids), Word.needs_review.is_(True)).distinct()
    ))
    return [
        {"char": item.char, "status": item.status, "has_review": item.needs_review or item.id in review_ids}
        for item in kanji
    ]

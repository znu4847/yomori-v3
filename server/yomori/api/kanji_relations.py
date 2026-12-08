from sqlalchemy import select
from sqlalchemy.orm import Session

from yomori.api.shapes import kanji_cards
from yomori.config import get_settings
from yomori.jmdict.lookup import open_dictionary
from yomori.kanjirel.lookup import has_relations, part_groups, radical_of, similar_chars
from yomori.models import Kanji


def kanji_relations(session: Session, char: str, order: tuple) -> dict:
    """한자 상세의 부수, "형태가 비슷한 한자"와 "구성 요소가 같은 한자". 사전에서 찾아 단어장에 있는 한자만 준다."""
    empty = {"radical": None, "similar": [], "same_part": []}
    path = get_settings().dictionary_path
    if not path.is_file():
        return empty

    def wordbook(chars) -> set[str]:
        return set(session.scalars(select(Kanji.char).where(Kanji.char.in_(list(chars)))))

    with open_dictionary(path) as connection:
        if not has_relations(connection):
            return empty
        similar = similar_chars(char, connection)
        groups = part_groups(char, connection, wordbook)
        radical = radical_of(char, connection)

    wanted = {*similar, *(member for group in groups for member in group.chars)} - {char}
    found = session.scalars(select(Kanji).where(Kanji.char.in_(wanted)).order_by(*order)).all()
    cards = {card["char"]: card for card in kanji_cards(session, found)}
    return {
        "radical": radical,
        # 닮은 순서 그대로다. 묶음 안은 한자 목록의 순서다.
        "similar": [cards[other] for other in similar if other in cards],
        "same_part": [
            {"part": group.part, "role": group.role, "kanji": [cards[member] for member in cards if member in group.chars]}
            for group in groups
        ],
    }

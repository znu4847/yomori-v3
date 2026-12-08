from sqlalchemy import select
from sqlalchemy.orm import Session

from yomori.api.shapes import kanji_cards
from yomori.config import get_settings
from yomori.jmdict.lookup import open_dictionary
from yomori.kanjisound.lookup import has_sounds, sound_groups
from yomori.models import Kanji


def kanji_sounds(session: Session, char: str, order: tuple) -> dict:
    """한자 상세의 "소리가 비슷한 한자". 단어장의 한자는 한자 칸, 사전에만 있는 상용한자는 글자만 준다."""
    path = get_settings().dictionary_path
    if not path.is_file():
        return {"same_sound": []}

    def wordbook(chars) -> set[str]:
        return set(session.scalars(select(Kanji.char).where(Kanji.char.in_(list(chars)))))

    with open_dictionary(path) as connection:
        if not has_sounds(connection):
            return {"same_sound": []}
        groups = sound_groups(char, connection, wordbook)

    wanted = {member for group in groups for member in group.chars}
    found = session.scalars(select(Kanji).where(Kanji.char.in_(wanted)).order_by(*order)).all()
    cards = {card["char"]: card for card in kanji_cards(session, found)}
    return {"same_sound": [
        {
            "phonetic": group.phonetic,
            "readings": group.readings,
            # 묶음 안은 한자 목록의 순서다.
            "kanji": [cards[member] for member in cards if member in group.chars],
            "others": group.others,
        }
        for group in groups
    ]}

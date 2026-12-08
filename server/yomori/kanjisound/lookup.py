from collections.abc import Callable, Iterable
from dataclasses import dataclass

from sqlalchemy import inspect, or_, select
from sqlalchemy.engine import Connection

from yomori.kanjisound.models import DictKanjiSound
from yomori.kanjisound.readings import matching

Wordbook = Callable[[Iterable[str]], set[str]]


@dataclass(frozen=True)
class SoundGroup:
    phonetic: str
    # 보고 있는 한자의 음독 가운데 묶음의 한자와 비슷한 것. 그 한자의 음독 순서다.
    readings: list[str]
    # 단어장에 있는 한자. 순서는 부르는 쪽이 정한다.
    chars: list[str]
    # 사전에만 있는 상용한자. 흔한 순서다.
    others: list[str]


def has_sounds(connection: Connection) -> bool:
    return inspect(connection).has_table(DictKanjiSound.__tablename__)


def sound_groups(char: str, connection: Connection, wordbook: Wordbook) -> list[SoundGroup]:
    """소리가 비슷한 한자. 이 한자를 음부로 쓰는 한자의 묶음이 먼저이고, 그 뒤가 이 한자의 음부의 묶음이다.
    음부를 함께 쓰고 음독이 비슷한 한자만 든다."""
    table = DictKanjiSound.__table__
    own = connection.execute(select(table).where(table.c.char == char)).first()
    if own is None or not own.on:
        return []
    keys = [char] + ([own.phonetic] if own.phonetic and own.phonetic != char else [])
    rows = {
        row.char: row for row in connection.execute(
            select(table).where(or_(table.c.phonetic.in_(keys), table.c.char.in_(keys)))
        )
    }
    known = wordbook(rows)

    groups = []
    for key in keys:
        # 음부 자신도 묶음에 든다(講의 冓의 묶음에 冓가 있으면). 그 음독이 비슷할 때다.
        members = [row for other, row in rows.items() if other != char and (row.phonetic == key or other == key)]
        matched = {row.char: matching(own.on, row.on) for row in members}
        members = [row for row in members if matched[row.char] and (row.char in known or row.jouyou)]
        if not members:
            continue
        readings = {reading for row in members for reading in matched[row.char]}
        groups.append(SoundGroup(
            phonetic=key,
            readings=[reading for reading in own.on if reading in readings],
            chars=[row.char for row in members if row.char in known],
            others=[row.char for row in sorted(
                (row for row in members if row.char not in known),
                key=lambda row: (row.frequency is None, row.frequency or 0, row.char),
            )],
        ))
    return groups

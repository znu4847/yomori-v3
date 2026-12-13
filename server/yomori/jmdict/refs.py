"""사전의 참조(xref)와 반의어(ant). 명세 "화면/v3 단어 상세"의 "단어장에 없는 비슷한 말·반대말"과 관련어의 후보.

참조는 "함께 보라"는 표시일 뿐 비슷한 말이라는 뜻이 아니어서 종류를 참조로 두고(비슷한 말 쪽에 보인다), 반의어는 반의다. 사전의 사본이 `dict_ref` 전에 만든 것이면
아무것도 내지 않는다(`python -m yomori.jmdict.load`로 다시 만든다).
"""
from collections import defaultdict
from collections.abc import Iterable
from itertools import batched

from sqlalchemy import inspect, select
from sqlalchemy.engine import Connection

from yomori.importer.readings import hiragana, kana_only
from yomori.jmdict.models import DictForm, DictRef

# 사전의 이름 → 관련어의 종류
KINDS = {"참조": "참조", "반의": "반의"}
CHUNK = 500
# 사전의 사본은 연결(Connection)로 읽는다. 줄의 열을 이름으로 읽는다
REF = tuple(DictRef.__table__.c)


def has_refs(connection: Connection) -> bool:
    return inspect(connection).has_table(DictRef.__tablename__)


def applies(ref, surface: str, reading: str, is_kanji: bool) -> bool:
    """그 뜻이 이 표기와 읽기에 쓰이는가. 가나 표기의 줄은 읽기만 본다."""
    kanji = not is_kanji or "*" in ref.applies_to_kanji or surface in ref.applies_to_kanji
    return kanji and ("*" in ref.applies_to_kana or reading in ref.applies_to_kana)


def target_reading(connection: Connection, ref) -> str | None:
    """참조가 가리키는 단어의 읽기. 원본에 읽기가 없으면 가나 표기는 그대로, 한자 표기는 사전의 첫 읽기(흔한 것부터)다."""
    if ref.reading:
        return ref.reading
    if kana_only(ref.text):
        return ref.text
    return connection.scalar(
        select(DictForm.reading).where(DictForm.surface == ref.text, DictForm.is_kanji)
        .order_by(DictForm.common.desc(), DictForm.id).limit(1)
    )


def references(connection: Connection, surface: str, reading: str) -> list[tuple[str, str, str]]:
    """단어 하나(표기, 읽기)를 사전이 가리키는 단어들: (종류, 표기, 읽기). 반의어가 참조보다 앞이고 같은 단어는 한 번이다."""
    if not has_refs(connection):
        return []
    forms = connection.execute(
        select(DictForm.entry_id, DictForm.reading, DictForm.is_kanji).where(DictForm.surface == surface)
    ).all()
    entries = {entry: is_kanji for entry, form_reading, is_kanji in forms if hiragana(form_reading) == hiragana(reading)}
    if not entries:
        return []
    rows = connection.execute(select(*REF).where(DictRef.entry_id.in_(entries)).order_by(DictRef.id)).all()
    found: dict[tuple[str, str], tuple[str, str, str]] = {}
    for ref in sorted(rows, key=lambda row: row.kind != "반의"):
        if not applies(ref, surface, reading, entries[ref.entry_id]):
            continue
        other = target_reading(connection, ref)
        key = (ref.text, hiragana(other or ""))
        if other is None or key == (surface, hiragana(reading)) or key in found:
            continue
        found[key] = (KINDS[ref.kind], ref.text, other)
    return list(found.values())


def links(connection: Connection, words: Iterable[tuple[int, str, str]]) -> dict[int, set[int]]:
    """단어장의 단어끼리 사전이 잇는 짝. 단어(id, 표기, 읽기)마다 사전이 가리키거나 그 단어를 가리키는 단어장의 단어다.
    관련어의 후보에 쓴다(잇지는 않는다). 한 번에 몇 번의 질의로 모은다."""
    words = list(words)
    result: dict[int, set[int]] = defaultdict(set)
    if not words or not has_refs(connection):
        return result
    by_key: dict[tuple[str, str], set[int]] = defaultdict(set)
    by_surface: dict[str, set[int]] = defaultdict(set)
    for word_id, surface, reading in words:
        by_key[surface, hiragana(reading)].add(word_id)
        by_surface[surface].add(word_id)
    # 단어장의 단어가 든 사전의 항목: 항목 → (단어 id, 표기, 읽기, 한자 표기인가)
    entries: dict[str, list[tuple[int, str, str, bool]]] = defaultdict(list)
    for chunk in batched(list(by_surface), CHUNK):
        for entry, surface, reading, is_kanji in connection.execute(
            select(DictForm.entry_id, DictForm.surface, DictForm.reading, DictForm.is_kanji)
            .where(DictForm.surface.in_(chunk))
        ):
            for word_id in by_key.get((surface, hiragana(reading)), ()):
                entries[entry].append((word_id, surface, reading, is_kanji))
    # 읽기가 없는 참조는 `references`와 같이 그 표기의 첫 읽기로 본다(줄과 후보가 같은 단어를 가리키게)
    readings: dict[str, str | None] = {}
    for chunk in batched(list(entries), CHUNK):
        for ref in connection.execute(select(*REF).where(DictRef.entry_id.in_(chunk))):
            if ref.text not in by_surface:
                continue
            if not ref.reading and ref.text not in readings:
                readings[ref.text] = target_reading(connection, ref)
            reading = ref.reading or readings[ref.text]
            targets = by_key.get((ref.text, hiragana(reading)), set()) if reading else set()
            for word_id, surface, reading, is_kanji in entries[ref.entry_id]:
                if not applies(ref, surface, reading, is_kanji):
                    continue
                for other in targets - {word_id}:
                    result[word_id].add(other)
                    result[other].add(word_id)
    return result

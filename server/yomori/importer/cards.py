from collections import defaultdict

from sqlalchemy import select
from sqlalchemy.orm import Session

from yomori.importer.parse import GAP, Card, without_gaps
from yomori.importer.readings import Reading, infer_reading_types, is_kanji
from yomori.importer.report import ImportReport
from yomori.importer.words import ImportedWord, WordKey
from yomori.kanjidic.lookup import KanjiEntry
from yomori.models import Kanji, KanjiReading, Word, WordKanji
from yomori.review import NO_TITLE_MEANING, suspect

CardPositions = dict[str, dict[WordKey, tuple[str, int]]]


def save_cards(
    session: Session, cards: list[Card], report: ImportReport,
) -> tuple[dict[str, Kanji], list[Card]]:
    kanji = {row.char: row for row in session.scalars(select(Kanji))}
    changed = []
    for card in cards:
        row = kanji.get(card.char)
        if row is None:
            row = kanji[card.char] = Kanji(char=card.char, status="등록")
            session.add(row)
            report.count("kanji", "created")
        elif row.status == "임시":
            row.status, row.book_id = "등록", card.book_id
            report.promoted_kanji.append(card.char)
            report.count("kanji", "updated")
        elif row.source_hash == card.source_hash:
            report.count("kanji", "skipped")
            continue
        else:
            report.count("kanji", "updated")

        if not row.edited:
            row.book_id, row.meaning = card.book_id, card.meaning
            if card.meaning is None and suspect(session, row, "뜻", NO_TITLE_MEANING, found_by="코드", current=""):
                report.needs_review.append({"kind": "kanji", "label": card.char, "note": row.review_note})
        elif card.char in report.promoted_kanji or (row.book_id, row.meaning) != (card.book_id, card.meaning):
            report.keep("kanji", card.char, f"카드: {card.book_id} {card.meaning or ''}".rstrip())
        row.source_hash = card.source_hash
        changed.append(card)

    if changed:
        session.flush()
        sync_readings(session, kanji, changed, report)
    return kanji, changed


def sync_readings(session: Session, kanji: dict[str, Kanji], cards: list[Card], report: ImportReport) -> None:
    existing: dict[int, dict[Reading, KanjiReading]] = defaultdict(dict)
    ids = [kanji[card.char].id for card in cards]
    for row in session.scalars(select(KanjiReading).where(KanjiReading.kanji_id.in_(ids)).order_by(KanjiReading.id)):
        existing[row.kanji_id][row.kind, row.reading, row.surface] = row

    for card in cards:
        kanji_id = kanji[card.char].id
        rows = existing[kanji_id]
        wanted = set(card.readings)
        for kind, reading, surface in card.readings:
            if (kind, reading, surface) not in rows:
                session.add(KanjiReading(kanji_id=kanji_id, kind=kind, reading=reading, surface=surface))
        for key, row in rows.items():
            if key in wanted:
                # 채운 읽기(사전, 에이전트)가 카드에도 있으면 카드의 것이 된다(35).
                if row.written_by != "옮겨 적음" and not row.edited:
                    row.written_by = "옮겨 적음"
                continue
            if row.edited:
                label = " ".join(part for part in (card.char, row.kind, row.surface, row.reading) if part)
                report.keep("kanji_reading", label, "카드에서 빠진 읽기를 남겼다")
            else:
                session.delete(row)


def add_provisional(
    session: Session, kanji: dict[str, Kanji], words: list[ImportedWord], report: ImportReport,
) -> None:
    for item in words:
        for char in item.word.surface:
            if is_kanji(char) and char not in kanji:
                row = kanji[char] = Kanji(char=char, status="임시")
                session.add(row)
                report.provisional_kanji.append(char)
                report.count("kanji", "created")


def load_readings(session: Session) -> dict[str, list[Reading]]:
    readings: dict[str, list[Reading]] = defaultdict(list)
    for char, kind, reading, surface in session.execute(
        select(Kanji.char, KanjiReading.kind, KanjiReading.reading, KanjiReading.surface)
        .join(KanjiReading).where(Kanji.status == "등록").order_by(KanjiReading.id)
    ):
        readings[char].append((kind, reading, surface))
    return readings


def reading_candidates(
    kanji: dict[str, Kanji], readings: dict[str, list[Reading]], dictionary: dict[str, KanjiEntry],
) -> dict[str, list[Reading]]:
    # 등록 한자는 카드의 음과 훈만, 임시 한자는 한자 사전의 음과 훈을 후보로 쓴다.
    # 사전의 것은 판별에만 쓰고 단어장에 저장하지 않는다.
    result = dict(readings)
    for char, entry in dictionary.items():
        if kanji[char].status == "임시":
            result[char] = entry.readings
    return result


def card_positions(cards: list[Card]) -> CardPositions:
    positions: CardPositions = {}
    for card in cards:
        entries = positions[card.char] = {}
        for word in card.words:
            assert word.section is not None and word.order is not None
            entries.setdefault((word.surface, word.reading), (word.section, word.order))
    return positions


def guess_reading_types(surface: str, reading: str, readings: dict[str, list[Reading]]) -> dict[int, str]:
    """그대로 맞는 후보로 한 번, 소리가 바뀐 꼴(連濁, 促音化)까지 넣어 한 번 맞춰 보고 정한다.

    바뀐 꼴까지 넣은 쪽이 정한 것을 쓰되, 그대로 맞는 쪽이 정한 것과 어긋나는 한자는 정하지 않는다.
    `稲荷鮨 いなりずし`의 鮨는 음 `し`가 그대로 맞지만 훈 `すし`의 連濁으로도 맞는다. 에이전트에게 넘긴다.
    """
    if GAP in surface:
        # 표현의 빈자리(`〜`)는 빼고 맞춰 본다. 돌려주는 자리는 빈자리를 센 표기의 자리다.
        places = [index for index, char in enumerate(surface) if char != GAP]
        inner = guess_reading_types(without_gaps(surface), reading, readings)
        return {places[index]: kind for index, kind in inner.items()}
    exact = infer_reading_types(surface, reading, readings)
    changed = infer_reading_types(surface, reading, readings, changes=True)
    return {index: kind for index, kind in changed.items() if exact.get(index, kind) == kind}


def link_missing_kanji(
    session: Session, words: list[ImportedWord], kanji: dict[str, Kanji],
    readings: dict[str, list[Reading]], positions: CardPositions,
) -> list[ImportedWord]:
    if not words:
        return []
    existing = set(session.execute(
        select(WordKanji.word_id, WordKanji.position).where(WordKanji.word_id.in_([item.word.id for item in words]))
    ))
    unknown = []
    for item in words:
        word = item.word
        inferred = guess_reading_types(word.surface, word.reading, readings)
        needs_task = False
        for index, char in enumerate(word.surface):
            if not is_kanji(char) or (word.id, index + 1) in existing:
                continue
            position = positions.get(char, {}).get((word.surface, word.reading))
            reading_type, order = position if position else (inferred.get(index, "모름"), None)
            session.add(WordKanji(
                word=word, kanji=kanji[char], position=index + 1, reading_type=reading_type, card_order=order,
            ))
            needs_task |= reading_type == "모름"
        if needs_task:
            unknown.append(item)
    return unknown


def sync_card_links(
    session: Session, cards: list[Card], kanji: dict[str, Kanji], positions: CardPositions,
    report: ImportReport,
) -> set[int]:
    if not cards:
        return set()
    chars = {kanji[card.char].id: card.char for card in cards}
    rows = session.execute(
        select(WordKanji, Word).join(Word).where(WordKanji.kanji_id.in_(chars))
        .order_by(WordKanji.id)
    )
    gone = set()
    reading_changed = set()
    for link, word in rows:
        char = chars[link.kanji_id]
        entry = positions[char].get((word.surface, word.reading))
        if entry is None and link.card_order is None:
            continue
        reading_type, order = entry if entry else (link.reading_type, None)
        if entry is None and (char, word.id) not in gone:
            gone.add((char, word.id))
            report.gone.append({"kanji": char, "word": str(word)})
        if (link.reading_type, link.card_order) == (reading_type, order):
            continue
        if link.edited:
            note = f"카드: {reading_type} {order}" if order is not None else "카드에서 단어가 빠졌다"
            report.keep("word_kanji", f"{word} · {char} ({link.position})", note)
        else:
            if link.reading_type != reading_type:
                reading_changed.add(word.id)
            link.reading_type, link.card_order = reading_type, order
    return reading_changed

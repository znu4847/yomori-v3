"""임시 한자의 음훈을 채운다. 상용한자는 상용한자표에서, 나머지는 `kanji_readings` 작업으로 에이전트가 고른다.

원래 규칙은 임시 한자의 음과 훈을 단어장에 채우지 않는 것이다. znu가 2026-12-05에 임시로 풀었다(35).
설정 `YOMORI_PROVISIONAL_READINGS=0`이면 채우지도 올리지도 않는다.

상용한자표는 한자 관계의 원본 폴더에 받아 둔 Kanjium `kanjidict.txt`의 상용 음독과 상용 훈독이다(30에서 받은 것).
그 표에 있는 한자는 코드가 바로 채운다(쓴 쪽은 사전). 표에 없는 한자(상용한자가 아닌 것)만 에이전트에게 묻는다.
작업의 입력과 출력의 모양은 `specs/agent-prompts.md`의 `kanji_readings`에 있다.

    python -m yomori.importer.kanji_readings [--batch 20]
    python -m yomori.importer.kanji_readings --enqueue

기본은 채울 한자의 수, 올릴 작업의 수, 어림 토큰을 보여 줄 뿐이고 아무것도 고치지 않는다.
`--enqueue`를 주면 상용한자는 바로 채우고 나머지는 큐에 올린다.
대상은 읽기가 하나도 없는 임시 한자 가운데 아직 물은 적이 없는 것이다.
대기 중이거나 받아 갔거나 끝난 `kanji_readings`가 이미 본 한자는 다시 올리지 않는다. 실패한 작업의 한자는 다시 올린다.
"""
import argparse
import re
import unicodedata
from collections import defaultdict
from pathlib import Path
from itertools import batched
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from yomori.config import get_settings
from yomori.importer.readings import hiragana
from yomori.kanjidic.lookup import KanjiEntry, Reading, has_kanji_dictionary, lookup_kanji
from yomori.kanjisound.load import GRADE, JOUYOU, KANJI, REG_ON, source_path
from yomori.models import Kanji, KanjiReading, Task, Word, WordKanji

KIND = "kanji_readings"
# 한 작업에 묶는 한자의 수
KANJI_READINGS_BATCH = 20
# 한자 하나에 딸려 보내는 단어의 수
READINGS_WORDS = 5
# 물은 것으로 치는 작업의 상태. 실패한 작업이 보던 한자는 다시 올린다.
ASKED_STATUSES = ("대기", "진행 중", "끝남")

# Kanjium `kanjidict.txt`의 상용 훈독 열. `なつ（かしい）`처럼 보내는 가나를 괄호에 넣는다.
REG_KUN = 7
KUN = re.compile(r"([ぁ-ゖー]+)(?:（([ぁ-ゖー]+)）)?")
# 상용한자표에서 채운 읽기의 쓴 쪽
FROM_TABLE = "사전"

# 어림 토큰. 2026-12-05에 사본에서 상용한자가 아닌 22자(20자와 2자 묶음)를 gpt-5.6-terra, 추론 high로 돌려 잰 값이다.
# 20자 묶음이 6,886~9,126 토큰(넷), 2자 묶음이 3,740~3,776 토큰이었다.
TOKENS_PER_TASK = 3300
TOKENS_PER_KANJI = 250


def candidates(entry: KanjiEntry) -> tuple[list[str], list[dict[str, str]]]:
    """한자 사전의 음과 훈을 카드의 꼴로. 음은 히라가나, 훈은 표기와 읽기다. 같은 것은 한 번만 둔다."""
    on: dict[str, None] = {}
    kun: dict[tuple[str, str], None] = {}
    for kind, reading, surface in entry.readings:
        if kind == "음":
            on[hiragana(reading)] = None
        else:
            kun[surface, reading] = None
    return list(on), [{"surface": surface, "reading": reading} for surface, reading in kun]


def jouyou_table(directory: Path | None = None) -> dict[str, list[Reading]] | None:
    """상용한자표의 음과 훈(카드의 꼴). 한자마다 한 줄이다. 원본 파일이 없으면 None이다."""
    path = source_path(directory or get_settings().dictionary_source_dir)
    if not path.is_file():
        return None
    table: dict[str, list[Reading]] = {}
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        fields = line.split("\t")
        if len(fields) <= GRADE or not fields[GRADE].startswith(JOUYOU):
            continue
        char = unicodedata.normalize("NFC", fields[KANJI])
        if len(char) != 1 or char in table:
            continue
        # `*`는 덜 쓰는 읽기의 표시다. 그것도 상용 읽기다.
        readings: list[Reading] = []
        for item in filter(None, fields[REG_ON].split("、")):
            reading = ("음", hiragana(item.strip("*")), "")
            if reading not in readings:
                readings.append(reading)
        for item in filter(None, fields[REG_KUN].split("、")):
            match = KUN.fullmatch(item.strip("*"))
            if match is None:
                continue
            stem, tail = match[1], match[2] or ""
            reading = ("훈", stem + tail, char + tail)
            if reading not in readings:
                readings.append(reading)
        if readings:
            table[char] = readings
    return table


def fill_from_table(session: Session, kanji: list[Kanji], table: dict[str, list[Reading]]) -> list[Kanji]:
    """상용한자표에 있는 한자의 음훈을 바로 채운다. 표에 없는 한자를 돌려준다."""
    rest = []
    for row in kanji:
        readings = table.get(row.char)
        if readings is None:
            rest.append(row)
            continue
        session.add_all(
            KanjiReading(kanji=row, kind=kind, reading=reading, surface=surface, written_by=FROM_TABLE)
            for kind, reading, surface in readings
        )
    session.flush()
    return rest


def asked_kanji(session: Session) -> set[str]:
    asked: set[str] = set()
    for target in session.scalars(select(Task.target).where(Task.kind == KIND, Task.status.in_(ASKED_STATUSES))):
        asked.update((target or {}).get("kanji", []))
    return asked


def waiting_kanji(session: Session, chars: list[str] | None = None) -> list[Kanji]:
    """읽기가 하나도 없고 아직 물은 적이 없는 임시 한자. id의 차례다."""
    has_reading = select(KanjiReading.id).where(KanjiReading.kanji_id == Kanji.id).exists()
    query = select(Kanji).where(Kanji.status == "임시", ~has_reading).order_by(Kanji.id)
    if chars is not None:
        query = query.where(Kanji.char.in_(chars))
    asked = asked_kanji(session)
    return [kanji for kanji in session.scalars(query) if kanji.char not in asked]


def kanji_words(session: Session, ids: list[int]) -> dict[int, list[dict[str, str]]]:
    words: dict[int, list[dict[str, str]]] = defaultdict(list)
    if not ids:
        return words
    for kanji_id, surface, reading in session.execute(
        select(WordKanji.kanji_id, Word.surface, Word.reading).join(Word, Word.id == WordKanji.word_id)
        .where(WordKanji.kanji_id.in_(ids)).order_by(WordKanji.kanji_id, Word.id)
    ):
        rows = words[kanji_id]
        if len(rows) < READINGS_WORDS and {"surface": surface, "reading": reading} not in rows:
            rows.append({"surface": surface, "reading": reading})
    return words


def readings_rows(
    session: Session, kanji: list[Kanji], dictionary: dict[str, KanjiEntry],
) -> list[dict[str, Any]]:
    """입력에 드는 한자의 줄. 한자 사전에 후보가 하나도 없는 한자는 뺀다."""
    words = kanji_words(session, [row.id for row in kanji])
    rows = []
    for row in kanji:
        entry = dictionary.get(row.char)
        if entry is None:
            continue
        on, kun = candidates(entry)
        if on or kun:
            rows.append({"char": row.char, "meaning": row.meaning or "", "on": on, "kun": kun, "words": words[row.id]})
    return rows


def readings_batches(rows: list[dict[str, Any]], size: int = KANJI_READINGS_BATCH) -> list[dict[str, Any]]:
    return [{"kanji": list(group)} for group in batched(rows, size)]


def make_tasks(
    rows: list[dict[str, Any]], size: int = KANJI_READINGS_BATCH, origin: str = "넣기", run_id: int | None = None,
) -> list[Task]:
    return [
        Task(kind=KIND, input=payload, target={"kanji": [row["char"] for row in payload["kanji"]]},
             status="대기", origin=origin, run_id=run_id)
        for payload in readings_batches(rows, size)
    ]


def load_dictionary(chars: list[str]) -> dict[str, KanjiEntry] | None:
    """한자 사전에서 찾는다. 사전 파일이나 한자 사전이 없으면 None이다."""
    from yomori.jmdict.lookup import open_dictionary

    path = get_settings().dictionary_path
    if not path.is_file():
        return None
    with open_dictionary(path) as connection:
        if not has_kanji_dictionary(connection):
            return None
        return lookup_kanji(chars, connection)


def queue_after_meaning(session: Session, chars: list[str], origin: str, run_id: int | None = None) -> None:
    """`kanji_meaning`이 뜻을 넣은 임시 한자에 이어서 음훈을 채운다. 설정이 꺼져 있으면 하지 않는다.

    상용한자표에 있는 한자는 바로 채우고, 나머지는 한자 사전에 후보가 있으면 `kanji_readings`로 올린다.
    `origin`은 뜻 작업의 것을 따른다. 화면 입력의 단계는 아니어서 그 입력(`intake`)에 묶지 않는다(예문과 같다).
    `run_id`도 뜻 작업의 것이다. 넣기에서 온 음훈 작업은 그 넣기의 것이라 넣기의 모델로 돌고 그 넣기의 숫자에 든다(v3 실험실).
    """
    if not chars or not get_settings().provisional_readings:
        return
    session.flush()
    kanji = waiting_kanji(session, chars)
    table = jouyou_table()
    if table is not None:
        kanji = fill_from_table(session, kanji, table)
    if not kanji:
        return
    dictionary = load_dictionary([row.char for row in kanji])
    if dictionary is None:
        return
    session.add_all(make_tasks(readings_rows(session, kanji, dictionary), origin=origin, run_id=run_id))


def estimate_tokens(tasks: int, kanji: int) -> int:
    return TOKENS_PER_TASK * tasks + TOKENS_PER_KANJI * kanji


def main() -> None:
    from yomori.db import make_engine

    parser = argparse.ArgumentParser(
        description="임시 한자의 음훈을 채울 수와 어림 토큰을 잰다. --enqueue를 주어야 채우고 큐에 올린다",
    )
    parser.add_argument("--batch", type=int, default=KANJI_READINGS_BATCH, help="한 작업에 묶는 한자의 수")
    parser.add_argument("--enqueue", action="store_true", help="상용한자는 바로 채우고 나머지는 큐에 올린다")
    args = parser.parse_args()
    if not get_settings().provisional_readings:
        print("설정이 꺼져 있다(YOMORI_PROVISIONAL_READINGS=0). 채우지도 올리지도 않는다")
        return
    table = jouyou_table()
    if table is None:
        parser.exit(1, "상용한자표(kanjium-kanjidict.txt)가 없다. python -m yomori.kanjisound.download를 먼저 돌린다\n")
    engine = make_engine()
    try:
        with Session(engine) as session:
            kanji = waiting_kanji(session)
            listed = [row for row in kanji if row.char in table]
            others = [row for row in kanji if row.char not in table]
            dictionary = load_dictionary([row.char for row in others]) if others else {}
            if dictionary is None:
                print("한자 사전이 없어 상용한자가 아닌 한자는 묻지 않는다(python -m yomori.kanjidic.load)")
                dictionary = {}
            rows = readings_rows(session, others, dictionary)
            tasks = -(-len(rows) // args.batch)
            print(f"음훈이 빈 임시 한자 {len(kanji)}자")
            print(f"상용한자표로 채울 것 {len(listed)}자(읽기 {sum(len(table[row.char]) for row in listed)}줄)")
            print(f"에이전트에게 물을 것 {len(rows)}자(상용한자가 아니고 사전에 후보가 있는 것). "
                  f"작업 {tasks}개(묶음 {args.batch}), 어림 {estimate_tokens(tasks, len(rows)):,} 토큰")
            if args.enqueue:
                fill_from_table(session, listed, table)
                queued = make_tasks(rows, args.batch)
                session.add_all(queued)
                session.commit()
                print(f"{len(listed)}자를 채웠다")
                if queued:
                    print(f"작업 {len(queued)}개를 올렸다(#{queued[0].id}~#{queued[-1].id})")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()

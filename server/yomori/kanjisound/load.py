import argparse
import re
import unicodedata
from collections import Counter
from itertools import batched
from pathlib import Path

from sqlalchemy import URL, create_engine, insert, inspect, select
from sqlalchemy.engine import Connection

from yomori.config import get_settings
from yomori.jmdict.models import DictKanji
from yomori.kanjirel.models import DictKanjiPart
from yomori.kanjisound.download import SOURCE_NAME
from yomori.kanjisound.models import DictKanjiSound
from yomori.kanjisound.readings import matching

# Kanjium `kanjidict.txt`의 열. 이름은 저장소의 `data/source_files/0_README.txt`에 있다.
KANJI, PHONETIC, TYPE, REG_ON, ONYOMI, GRADE, FREQUENCY = 0, 3, 5, 6, 8, 12, 15
# Kanjium이 상형자, 지사자라고 적은 한자. 부품에서 음부를 고르지 않는다(至의 厶).
NOT_PHONETIC_TYPES = {"Pictograph", "Ideograph"}
# KanjiVG가 소리 부분이라고 적지 않은 부품을 음부로 볼 때의 가장 작은 획수. 17의 `PART_MIN_STROKES`와 같다.
PART_MIN_STROKES = 3
KATAKANA = re.compile(r"[ァ-ヴー]+")
# 음독 뒤의 들어온 때의 표시. `コウ(漢)`, `ボッ(慣)`.
ORIGIN = re.compile(r"\(.*?\)")
JOUYOU = ("Jōyō", "Kyōiku-Jōyō")


def source_path(directory: Path) -> Path:
    return directory / SOURCE_NAME


def has_source(directory: Path) -> bool:
    return source_path(directory).is_file()


def _readings(text: str, *, marked: bool) -> list[str]:
    readings = []
    for item in text.split("、"):
        # 상용 음독의 `*`는 덜 쓰는 음독의 표시다. 그것도 상용 음독이다.
        item = item.strip("*") if marked else ORIGIN.sub("", item)
        if KATAKANA.fullmatch(item) and item not in readings:
            readings.append(item)
    return readings


def _encoded(char: str) -> bool:
    # Unicode에 없는 음부 셋은 사용자 영역의 글자다. 화면에 보이지 않으므로 음부로 치지 않는다.
    return len(char) == 1 and not 0xE000 <= ord(char) <= 0xF8FF


def kanjium_rows(source: Path) -> tuple[dict[str, dict], set[str]]:
    """Kanjium의 한자마다의 줄과, 상형자·지사자라고 적힌 한자."""
    rows: dict[str, dict] = {}
    not_phonetic: set[str] = set()
    for line in source.read_text(encoding="utf-8-sig").splitlines():
        fields = line.split("\t")
        if len(fields) <= FREQUENCY:
            continue
        # 옛 글자꼴로 다시 적힌 줄(호환 한자 暑 등)은 같은 글자다. 먼저 나온 줄을 쓴다.
        char = unicodedata.normalize("NFC", fields[KANJI])
        if len(char) != 1 or char in rows:
            continue
        if fields[TYPE] in NOT_PHONETIC_TYPES:
            not_phonetic.add(char)
        phonetic = unicodedata.normalize("NFC", fields[PHONETIC]) or None
        # 등급은 `Jōyō (…)`, `Kyōiku-Jōyō (…)`로 시작한다. `Jinmeiyō (traditional variant of Jōyō)`는 상용한자가 아니다.
        jouyou = fields[GRADE].startswith(JOUYOU)
        # 상용한자는 상용 음독만 본다. 상용 음독이 없는 상용한자(皿, 畑)는 음독이 없다고 본다.
        on = _readings(fields[REG_ON], marked=True) if jouyou else _readings(fields[ONYOMI], marked=False)
        rows[char] = {
            "char": char,
            "phonetic": phonetic if phonetic and _encoded(phonetic) else None,
            "source": "kanjium" if phonetic and _encoded(phonetic) else None,
            "on": on,
            "jouyou": jouyou,
            "frequency": int(fields[FREQUENCY]) if fields[FREQUENCY].isdigit() else None,
        }
    return rows, not_phonetic


def sound_rows(connection: Connection, source: Path) -> list[dict]:
    rows, not_phonetic = kanjium_rows(source)
    tables = inspect(connection)
    # Kanjium에 없는 한자의 음독은 KANJIDIC2에서 가져온다.
    if tables.has_table(DictKanji.__tablename__):
        for char, on in connection.execute(select(DictKanji.char, DictKanji.on)):
            if char not in rows:
                rows[char] = {"char": char, "phonetic": None, "source": None, "on": list(on), "jouyou": False,
                              "frequency": None}
    # 음부가 적혀 있지 않은 한자는 KanjiVG의 맨 위 부품에서 음부를 고른다. 부품의 차례대로 처음 맞는 것 하나다.
    # 부수는 소리 부분이 아니다(塔의 土는 부수라서 吐와 묶지 않는다).
    # KanjiVG가 소리 부분이라고 적은 부품은 음독이 비슷하면 된다(堀의 屈, 汁의 十).
    # 적지 않은 부품은 세 획 이상이고 음독이 똑같아야 한다. 상형자·지사자라고 적힌 한자에서는 고르지 않는다.
    # 탁음이나 촉음으로 넓히면 湿의 日(シツ, ジツ), 直의 十(ジキ, ジッ), 診의 人(シン, ジン)이 잘못 걸린다.
    if tables.has_table(DictKanjiPart.__tablename__):
        table = DictKanjiPart.__table__
        for part in connection.execute(select(table).where(table.c.radical.is_(False)).order_by(table.c.id)):
            row, phonetic = rows.get(part.char), rows.get(part.part)
            if row is None or phonetic is None or row["phonetic"] is not None or part.part == part.char:
                continue
            if part.phon:
                found = bool(matching(row["on"], phonetic["on"]))
            else:
                found = (
                    part.strokes >= PART_MIN_STROKES and part.char not in not_phonetic
                    and bool(set(row["on"]) & set(phonetic["on"]))
                )
            if found:
                row["phonetic"], row["source"] = part.part, "kanjivg"
    # 음부가 단어장의 한자가 아니어도(冓) 그 글자의 줄이 있어야 묶음의 이름을 낸다.
    for row in list(rows.values()):
        if row["phonetic"] and row["phonetic"] not in rows:
            rows[row["phonetic"]] = {"char": row["phonetic"], "phonetic": None, "source": None, "on": [],
                                     "jouyou": False, "frequency": None}
    return list(rows.values())


def write_sounds(connection: Connection, directory: Path) -> Counter:
    # 이 표만 통째로 새로 만든다. 같은 파일의 다른 표는 건드리지 않는다.
    table = DictKanjiSound.__table__
    rows = sound_rows(connection, source_path(directory))
    table.drop(connection, checkfirst=True)
    table.create(connection)
    for batch in batched(rows, 2000):
        connection.execute(insert(table), list(batch))
    return Counter(row["source"] for row in rows)


def load(directory: str | Path | None = None) -> Counter:
    settings = get_settings()
    path = settings.dictionary_source_dir if directory is None else Path(directory)
    if not has_source(path):
        raise FileNotFoundError(
            f"{source_path(path)}가 없습니다. python -m yomori.kanjisound.download를 실행하세요."
        )
    if not settings.dictionary_path.is_file():
        raise FileNotFoundError(
            f"{settings.dictionary_path}에 사전이 없습니다. python -m yomori.jmdict.load를 먼저 실행하세요."
        )
    engine = create_engine(URL.create("sqlite", database=str(settings.dictionary_path)))
    try:
        with engine.begin() as connection:
            return write_sounds(connection, path)
    finally:
        engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description="한자의 음부와 음독을 사전 파일에 넣습니다.")
    parser.add_argument("directory", nargs="?", type=Path, metavar="폴더")
    args = parser.parse_args()
    try:
        counts = load(args.directory)
    except FileNotFoundError as exc:
        parser.exit(1, f"{exc}\n")
    print(
        f"한자 {sum(counts.values()):,}자를 넣었습니다. 음부가 있는 한자: "
        f"Kanjium {counts['kanjium']:,}자, KanjiVG의 부품에서 고른 것 {counts['kanjivg']:,}자."
    )


if __name__ == "__main__":
    main()

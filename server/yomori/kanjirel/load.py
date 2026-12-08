import argparse
import gzip
import xml.etree.ElementTree as ET
from collections.abc import Iterator
from itertools import batched
from pathlib import Path

from sqlalchemy import URL, create_engine, insert
from sqlalchemy.engine import Connection

from yomori.config import get_settings
from yomori.kanjirel.models import DictKanjiPart, DictKanjiSimilar

KVG = "{http://kanjivg.tagaini.net}"
# 부수 표시 가운데 Nelson 사전의 것(`nelson`)은 쓰지 않는다. 흔히 아는 부수와 다르다.
RADICAL_KINDS = {"general", "tradit"}
# 받아 두는 이름과 표의 `source`. 이름은 `download.py`의 `FILES`와 같다.
SIMILAR_SOURCES = {
    "kanjium-lookalikes.txt": "lookalike",
    "yencken-flashcards.csv": "flashcard",
    "yencken-stroke.csv": "stroke",
    "yencken-radical.csv": "radical",
}


def latest_kanjivg(directory: Path) -> Path | None:
    sources = (path for path in directory.glob("kanjivg-*.xml.gz") if path.is_file())
    return max(sources, key=lambda path: (path.stat().st_mtime_ns, path.name), default=None)


def has_sources(directory: Path) -> bool:
    return latest_kanjivg(directory) is not None and all((directory / name).is_file() for name in SIMILAR_SOURCES)


def _top_groups(group: ET.Element, char: str) -> Iterator[ET.Element]:
    # 이름 없는 묶음은 건너 그 안을 본다. 裏는 衣의 윗부분과 이름 없는 묶음(里, 衣의 아랫부분)으로 적혀 있다.
    # 글자 자신의 이름이 붙은 묶음도 건넌다. 竜은 竜의 묶음 안에 立이 있다.
    for child in group.findall("g"):
        if child.get(KVG + "element") in (None, char):
            yield from _top_groups(child, char)
        else:
            yield child


def _strokes(group: ET.Element, top: ET.Element) -> int:
    if not group.get(KVG + "part"):
        return sum(1 for _ in group.iter("path"))
    # 둘로 나뉘어 적힌 부품(街의 行)은 조각의 획을 더한다. 뒤 조각이 다른 부품의 안에 있을 때도 있다(乗의 千).
    name, number = group.get(KVG + "element"), group.get(KVG + "number")
    return sum(
        sum(1 for _ in piece.iter("path")) for piece in top.iter("g")
        if piece.get(KVG + "part") and piece.get(KVG + "element") == name and piece.get(KVG + "number") == number
    )


def part_rows(source: Path) -> Iterator[dict]:
    with gzip.open(source) as stream:
        for _, kanji in ET.iterparse(stream):
            if kanji.tag != "kanji":
                continue
            # 글자는 id의 코드로 안다(`kvg:kanji_06e05`). 맨 위 묶음에 적힌 글자는 틀린 것이 있다.
            char = chr(int(kanji.get("id").rpartition("_")[2], 16))
            top = kanji.find("g")
            parts: dict[str, dict] = {}
            for group in _top_groups(top, char) if top is not None else ():
                part = group.get(KVG + "element")
                # 글자가 아닌 이름(`CDP-8BC4`, `⿱日隹`)이 붙은 묶음은 부품으로 치지 않는다.
                if len(part) != 1:
                    continue
                row = parts.setdefault(part, {"char": char, "part": part, "phon": False, "radical": False, "strokes": 0})
                # 소리 부분의 표시는 부품과 글자가 같을 때만 믿는다. 勲의 灬에는 `熏V2`라고 적혀 있다.
                row["phon"] |= group.get(KVG + "phon") == part
                row["radical"] |= group.get(KVG + "radical") in RADICAL_KINDS
                # 두 번 나오는 부품(林의 木)은 한 줄이다.
                row["strokes"] = max(row["strokes"], _strokes(group, top))
            yield from parts.values()
            kanji.clear()


def similar_rows(directory: Path) -> Iterator[dict]:
    for name, kind in SIMILAR_SOURCES.items():
        for line in (directory / name).read_text(encoding="utf-8-sig").splitlines():
            if kind == "lookalike":
                # 글자, 탭, 쉼표로 이은 닮은 글자.
                char, _, others = line.partition("\t")
                pairs = [(other, None) for other in others.split(",")]
            elif kind == "flashcard":
                # 번호, 글자, 붙여 쓴 닮은 글자.
                fields = line.split()
                if len(fields) != 3:
                    continue
                char, pairs = fields[1], [(other, None) for other in fields[2]]
            else:
                # 글자 뒤에 닮은 글자와 점수가 번갈아 나온다.
                fields = line.split()
                char = fields[0] if fields else ""
                pairs = [(fields[index], float(fields[index + 1])) for index in range(1, len(fields) - 1, 2)]
            for other, score in pairs:
                if len(char) == 1 and len(other) == 1 and other != char:
                    yield {"char": char, "other": other, "source": kind, "score": score}


def write_relations(connection: Connection, directory: Path) -> tuple[int, int]:
    # 두 표만 통째로 새로 만든다. 같은 파일의 다른 표는 건드리지 않는다.
    counts = []
    for table, rows in (
        (DictKanjiPart.__table__, part_rows(latest_kanjivg(directory))),
        (DictKanjiSimilar.__table__, similar_rows(directory)),
    ):
        table.drop(connection, checkfirst=True)
        table.create(connection)
        count = 0
        for batch in batched(rows, 2000):
            connection.execute(insert(table), list(batch))
            count += len(batch)
        counts.append(count)
    return counts[0], counts[1]


def load(directory: str | Path | None = None) -> tuple[int, int]:
    settings = get_settings()
    path = settings.dictionary_source_dir if directory is None else Path(directory)
    if not has_sources(path):
        raise FileNotFoundError(
            f"{path}에 한자 관계의 원본이 다 있지 않습니다. python -m yomori.kanjirel.download를 실행하세요."
        )
    if not settings.dictionary_path.is_file():
        raise FileNotFoundError(
            f"{settings.dictionary_path}에 사전이 없습니다. python -m yomori.jmdict.load를 먼저 실행하세요."
        )
    engine = create_engine(URL.create("sqlite", database=str(settings.dictionary_path)))
    try:
        with engine.begin() as connection:
            return write_relations(connection, path)
    finally:
        engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description="한자의 부품과 형태가 비슷한 한자를 사전 파일에 넣습니다.")
    parser.add_argument("directory", nargs="?", type=Path, metavar="폴더")
    args = parser.parse_args()
    try:
        parts, similar = load(args.directory)
    except FileNotFoundError as exc:
        parser.exit(1, f"{exc}\n")
    print(f"부품 {parts:,}줄, 형태가 비슷한 쌍 {similar:,}줄을 넣었습니다.")


if __name__ == "__main__":
    main()

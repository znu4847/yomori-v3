import argparse
import json
from itertools import batched
from pathlib import Path

from sqlalchemy import URL, create_engine, insert
from sqlalchemy.engine import Connection

from yomori.config import get_settings
from yomori.jmdict.models import DictKanji


def latest_source(directory: Path) -> Path | None:
    sources = (path for path in directory.glob("kanjidic2-*.json") if path.is_file())
    return max(sources, key=lambda path: (path.stat().st_mtime_ns, path.name), default=None)


def kanji_rows(document: dict):
    for character in document["characters"]:
        groups = (character["readingMeaning"] or {}).get("groups", [])
        values: dict[str, list[str]] = {"ja_on": [], "ja_kun": [], "korean_h": []}
        for group in groups:
            for reading in group["readings"]:
                if reading["type"] in values and reading["value"] not in values[reading["type"]]:
                    values[reading["type"]].append(reading["value"])
        yield {
            "char": character["literal"], "on": values["ja_on"], "kun": values["ja_kun"],
            "korean": values["korean_h"],
        }


def write_kanji(connection: Connection, source: Path) -> int:
    # 한자 사전의 표만 통째로 새로 만든다. 같은 파일의 JMdict 표는 건드리지 않는다.
    with source.open(encoding="utf-8") as stream:
        document = json.load(stream)
    table = DictKanji.__table__
    table.drop(connection, checkfirst=True)
    table.create(connection)
    rows = list(kanji_rows(document))
    for batch in batched(rows, 2000):
        connection.execute(insert(table), batch)
    return len(rows)


def load(source: str | Path | None = None) -> int:
    settings = get_settings()
    path = latest_source(settings.dictionary_source_dir) if source is None else Path(source)
    if path is None:
        raise FileNotFoundError(
            f"{settings.dictionary_source_dir}에 한자 사전 원본이 없습니다. "
            "python -m yomori.kanjidic.download를 실행하세요."
        )
    engine = create_engine(URL.create("sqlite", database=str(settings.dictionary_path)))
    try:
        with engine.begin() as connection:
            return write_kanji(connection, path)
    finally:
        engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description="KANJIDIC2 JSON을 사전 파일에 넣습니다.")
    parser.add_argument("source", nargs="?", type=Path, metavar="JSON")
    args = parser.parse_args()
    try:
        count = load(args.source)
    except FileNotFoundError as exc:
        parser.exit(1, f"{exc}\n")
    print(f"한자 {count:,}자를 넣었습니다.")


if __name__ == "__main__":
    main()

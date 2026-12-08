import argparse
import json
from itertools import batched
from pathlib import Path
from tempfile import NamedTemporaryFile

from sqlalchemy import URL, create_engine, insert

from yomori.config import get_settings
from yomori.jmdict.models import DictForm, DictMeta, DictSense, DictionaryBase
from yomori.kanjidic.load import latest_source as latest_kanji_source, write_kanji
from yomori.kanjirel.load import has_sources as has_relation_sources, write_relations
from yomori.kanjisound.load import has_source as has_sound_source, write_sounds


def latest_source(directory: Path) -> Path:
    sources = (path for path in directory.glob("jmdict-eng-*.json") if path.is_file())
    latest = max(sources, key=lambda path: (path.stat().st_mtime_ns, path.name), default=None)
    if latest is None:
        raise FileNotFoundError(
            f"{directory}에 사전 원본이 없습니다. python -m yomori.jmdict.download를 실행하세요."
        )
    return latest


def form_rows(word: dict):
    for kanji in word["kanji"]:
        surface = kanji["text"]
        for kana in word["kana"]:
            scope = kana["appliesToKanji"]
            if "*" in scope or surface in scope:
                yield {
                    "surface": surface,
                    "reading": kana["text"],
                    "common": kanji["common"] and kana["common"],
                    "entry_id": word["id"],
                    "is_kanji": True,
                    "tags": kanji["tags"],
                }

    for kana in word["kana"]:
        yield {
            "surface": kana["text"],
            "reading": kana["text"],
            "common": kana["common"],
            "entry_id": word["id"],
            "is_kanji": False,
            "tags": kana["tags"],
        }


def sense_rows(word: dict):
    for sense in word["sense"]:
        yield {
            "entry_id": word["id"],
            "pos": sense["partOfSpeech"],
            "glosses": [gloss["text"] for gloss in sense["gloss"] if gloss["lang"] == "eng"],
            "applies_to_kanji": sense["appliesToKanji"],
            "applies_to_kana": sense["appliesToKana"],
        }


def load(source: str | Path | None = None) -> tuple[int, str]:
    settings = get_settings()
    path = latest_source(settings.dictionary_source_dir) if source is None else Path(source)
    with path.open(encoding="utf-8") as stream:
        document = json.load(stream)
    words = document["words"]

    with NamedTemporaryFile(dir=settings.data_dir, prefix=".jmdict-", suffix=".sqlite3", delete=False) as output:
        temporary_path = Path(output.name)

    form_insert = insert(DictForm.__table__)
    sense_insert = insert(DictSense.__table__)
    try:
        engine = create_engine(URL.create("sqlite", database=str(temporary_path)))
        try:
            with engine.begin() as connection:
                DictionaryBase.metadata.create_all(
                    connection, tables=[DictForm.__table__, DictSense.__table__, DictMeta.__table__],
                )
                connection.execute(insert(DictMeta.__table__), {
                    "id": 1,
                    "version": document["version"],
                    "dict_date": document["dictDate"],
                    "tags": document["tags"],
                })
                for batch in batched(words, 2000):
                    forms = [row for word in batch for row in form_rows(word)]
                    senses = [row for word in batch for row in sense_rows(word)]
                    if forms:
                        connection.execute(form_insert, forms)
                    if senses:
                        connection.execute(sense_insert, senses)
                # 파일을 통째로 새로 만드므로 한자 사전도 원본이 있으면 함께 다시 넣는다.
                kanji_source = latest_kanji_source(settings.dictionary_source_dir)
                if kanji_source is not None:
                    write_kanji(connection, kanji_source)
                # 한자 관계도 같다.
                if has_relation_sources(settings.dictionary_source_dir):
                    write_relations(connection, settings.dictionary_source_dir)
                # 음부도 같다. 한자 사전과 한자 관계를 넣은 뒤에 넣는다. 그 둘에서 음독과 부품을 읽는다.
                if has_sound_source(settings.dictionary_source_dir):
                    write_sounds(connection, settings.dictionary_source_dir)
        finally:
            engine.dispose()
        temporary_path.replace(settings.dictionary_path)
    finally:
        temporary_path.unlink(missing_ok=True)

    return len(words), document["dictDate"]


def main() -> None:
    parser = argparse.ArgumentParser(description="JMdict JSON을 SQLite에 넣습니다.")
    parser.add_argument("source", nargs="?", type=Path, metavar="JSON")
    args = parser.parse_args()
    try:
        count, date = load(args.source)
    except FileNotFoundError as exc:
        parser.exit(1, f"{exc}\n")
    print(f"단어 {count:,}개를 넣었습니다. 사전 날짜 {date}.")


if __name__ == "__main__":
    main()

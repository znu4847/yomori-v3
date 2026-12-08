import argparse
from collections import defaultdict
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy import URL, create_engine, select
from sqlalchemy.engine import Connection

from yomori.config import get_settings
from yomori.jmdict.models import DictForm, DictMeta, DictSense


@dataclass
class Candidate:
    reading: str
    common: bool
    entry_id: str
    pos: list[str] = field(default_factory=list)
    pos_labels: list[str] = field(default_factory=list)
    glosses: list[list[str]] = field(default_factory=list)


def lookup(surface: str, db_path: str | Path | None = None) -> list[Candidate]:
    with open_dictionary(db_path) as connection:
        return lookup_with_connection(surface, connection)


@contextmanager
def open_dictionary(db_path: str | Path | None = None) -> Iterator[Connection]:
    path = get_settings().dictionary_path if db_path is None else Path(db_path)
    if not path.is_file():
        raise FileNotFoundError(f"{path}에 사전이 없습니다. python -m yomori.jmdict.load를 실행하세요.")

    url = URL.create("sqlite", database=path.resolve().as_uri(), query={"mode": "ro", "uri": "true"})
    engine = create_engine(url)
    try:
        with engine.connect() as connection:
            yield connection
    finally:
        engine.dispose()


def lookup_with_connection(surface: str, connection: Connection) -> list[Candidate]:
    kanji_by_entry = defaultdict(lambda: defaultdict(set))
    forms = connection.execute(
        select(
            DictForm.surface, DictForm.reading, DictForm.common, DictForm.entry_id, DictForm.is_kanji,
        ).where(DictForm.surface == surface).order_by(DictForm.id)
    ).all()
    if not forms:
        return []
    entry_ids = {form.entry_id for form in forms}
    sense_rows = connection.execute(
        select(DictSense.__table__).where(DictSense.entry_id.in_(entry_ids)).order_by(DictSense.id)
    ).all()
    kana_entry_ids = {form.entry_id for form in forms if not form.is_kanji}
    if kana_entry_ids:
        kanji_forms = connection.execute(
            select(DictForm.entry_id, DictForm.reading, DictForm.surface).where(
                DictForm.entry_id.in_(kana_entry_ids), DictForm.is_kanji.is_(True),
            )
        )
        for form in kanji_forms:
            kanji_by_entry[form.entry_id][form.reading].add(form.surface)
    tags = connection.scalar(select(DictMeta.tags))

    senses = defaultdict(list)
    for sense in sense_rows:
        senses[sense.entry_id].append(sense)

    candidates: dict[str, Candidate] = {}
    # 같은 항목의 같은 읽기가 두 표기 방식으로 맞아도 뜻은 한 번만 붙인다.
    forms_by_reading = defaultdict(set)
    for form in forms:
        if form.reading not in candidates:
            candidates[form.reading] = Candidate(form.reading, form.common, form.entry_id)
        else:
            candidates[form.reading].common |= form.common
        forms_by_reading[form.entry_id, form.reading].add(form.is_kanji)
    for (entry_id, reading), form_types in forms_by_reading.items():
        candidate = candidates[reading]
        if False in form_types:
            entry_kanji = kanji_by_entry.get(entry_id)
            # 한자 표기가 없는 항목은 가나 제한만 적용한다.
            kanji_scope = None if entry_kanji is None else entry_kanji.get(reading, set())
        else:
            kanji_scope = {surface}
        for sense in senses[entry_id]:
            kana_matches = "*" in sense.applies_to_kana or reading in sense.applies_to_kana
            kanji_matches = (
                kanji_scope is None
                or "*" in sense.applies_to_kanji
                or not kanji_scope.isdisjoint(sense.applies_to_kanji)
            )
            if kana_matches and kanji_matches:
                candidate.glosses.append(sense.glosses)
                for tag in sense.pos:
                    if tag not in candidate.pos:
                        candidate.pos.append(tag)
                        candidate.pos_labels.append(tags[tag])

    return sorted(candidates.values(), key=lambda candidate: not candidate.common)


def main() -> None:
    parser = argparse.ArgumentParser(description="JMdict에서 표기로 찾습니다.")
    parser.add_argument("surface", metavar="표기")
    args = parser.parse_args()
    try:
        candidates = lookup(args.surface)
    except FileNotFoundError as exc:
        parser.exit(1, f"{exc}\n")
    if not candidates:
        print("사전에 없습니다.")
    for candidate in candidates:
        common = "흔함" if candidate.common else "드묾"
        print(f"{candidate.reading} ({common})")
        labels = [f"{tag} ({label})" for tag, label in zip(candidate.pos, candidate.pos_labels)]
        if labels:
            print("  " + ", ".join(labels))
        for glosses in candidate.glosses:
            print("  - " + ", ".join(glosses))


if __name__ == "__main__":
    main()

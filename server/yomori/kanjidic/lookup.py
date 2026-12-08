import argparse
from collections.abc import Iterable
from dataclasses import dataclass

from sqlalchemy import inspect, select
from sqlalchemy.engine import Connection

from yomori.jmdict.lookup import open_dictionary
from yomori.jmdict.models import DictKanji

Reading = tuple[str, str, str]


@dataclass(frozen=True)
class KanjiEntry:
    char: str
    on: list[str]
    kun: list[str]
    korean: list[str]

    @property
    def readings(self) -> list[Reading]:
        # 카드의 음과 훈과 같은 꼴로 바꾼다. `たた.く`는 표기 `叩く`와 읽기 `たたく`다.
        # 줄표가 붙은 음(王의 `-ノウ`)은 連声으로 바뀐 꼴이다. 후보로 쓰지 않는다.
        # 책은 그렇게 읽는 단어를 특에 싣는다(`親王 しんのう`). 넣어서 재 보니 맞힌 것 없이 둘을 틀렸다.
        result: list[Reading] = [("음", value, "") for value in self.on if "-" not in value]
        for value in self.kun:
            stem, _, tail = value.strip("-").partition(".")
            if stem:
                result.append(("훈", stem + tail, self.char + tail))
        return result


def has_kanji_dictionary(connection: Connection) -> bool:
    return inspect(connection).has_table(DictKanji.__tablename__)


def lookup_kanji(chars: Iterable[str], connection: Connection) -> dict[str, KanjiEntry]:
    wanted = sorted(set(chars))
    found: dict[str, KanjiEntry] = {}
    table = DictKanji.__table__
    for start in range(0, len(wanted), 500):
        rows = connection.execute(select(table).where(table.c.char.in_(wanted[start:start + 500])))
        for row in rows:
            found[row.char] = KanjiEntry(row.char, row.on, row.kun, row.korean)
    return found


def main() -> None:
    parser = argparse.ArgumentParser(description="한자 사전에서 글자로 찾습니다.")
    parser.add_argument("char", metavar="한자")
    args = parser.parse_args()
    try:
        with open_dictionary() as connection:
            entry = lookup_kanji([args.char], connection).get(args.char) if has_kanji_dictionary(connection) else None
    except FileNotFoundError as exc:
        parser.exit(1, f"{exc}\n")
    if entry is None:
        print("한자 사전에 없습니다.")
        return
    print("음: " + ", ".join(entry.on))
    print("훈: " + ", ".join(entry.kun))
    print("한국어 음: " + ", ".join(entry.korean))


if __name__ == "__main__":
    main()

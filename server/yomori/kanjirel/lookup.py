import argparse
from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass

from sqlalchemy import inspect, or_, select
from sqlalchemy.engine import Connection

from yomori.jmdict.lookup import open_dictionary
from yomori.kanjirel.models import DictKanjiPart, DictKanjiSimilar

# 어디에나 있는 부품으로는 묶지 않는다. 한두 획짜리 부품과, 단어장에서 이보다 많은 한자가 쓰는 부품이다.
PART_MIN_STROKES = 3
PART_LIMIT = 12
# 닮은 정도의 선. 획으로 잰 점수만으로는 이만큼, 부품으로 잰 점수가 함께 높으면 그보다 낮아도 닮았다고 본다.
STROKE_ALONE = 0.8
STROKE_WITH_RADICAL = 0.65
RADICAL_WITH_STROKE = 0.65
HUMAN_SOURCES = {"lookalike", "flashcard"}

Wordbook = Callable[[Iterable[str]], set[str]]


@dataclass(frozen=True)
class PartGroup:
    part: str
    role: str | None
    chars: list[str]


def has_relations(connection: Connection) -> bool:
    tables = inspect(connection)
    return tables.has_table(DictKanjiPart.__tablename__) and tables.has_table(DictKanjiSimilar.__tablename__)


def similar_chars(char: str, connection: Connection) -> list[str]:
    """형태가 비슷한 한자. 닮은 순서다. 사람이 고른 것이 먼저이고 그 뒤는 획으로 잰 점수가 높은 순이다."""
    table = DictKanjiSimilar.__table__
    rows = connection.execute(select(table).where(or_(table.c.char == char, table.c.other == char)))
    return _ranked(char, rows)


def similar_map(chars: Iterable[str], connection: Connection) -> dict[str, list[str]]:
    """여러 한자의 형태가 비슷한 한자를 한 번에. 값은 `similar_chars`와 같다."""
    table = DictKanjiSimilar.__table__
    wanted = sorted(set(chars))
    rows: dict[str, list] = defaultdict(list)
    for start in range(0, len(wanted), 400):
        part = wanted[start:start + 400]
        for row in connection.execute(select(table).where(or_(table.c.char.in_(part), table.c.other.in_(part)))):
            for char in {row.char, row.other} & set(part):
                rows[char].append(row)
    return {char: _ranked(char, rows[char]) for char in wanted}


def _ranked(char: str, rows: Iterable) -> list[str]:
    human: set[str] = set()
    scores: dict[str, dict[str, float]] = defaultdict(dict)
    for row in rows:
        other = row.other if row.char == char else row.char
        if row.source in HUMAN_SOURCES:
            human.add(other)
        else:
            scores[other][row.source] = max(row.score, scores[other].get(row.source, 0.0))

    def stroke(other: str) -> float:
        return scores[other].get("stroke", 0.0)

    measured = {
        other for other, score in scores.items()
        if stroke(other) >= STROKE_ALONE
        or (stroke(other) >= STROKE_WITH_RADICAL and score.get("radical", 0.0) >= RADICAL_WITH_STROKE)
    }
    return sorted(human | measured, key=lambda other: (other not in human, -stroke(other), other))


def radical_of(char: str, connection: Connection) -> str | None:
    """부수. 맨 위에서 갈라지는 부품 가운데 부수인 것이다(清의 氵).
    갈라지지 않는 한자(日, 言)는 다른 한자에서 부수로 쓰이면 그 한자 자신이 부수다. 둘 다 아니면 모른다."""
    table = DictKanjiPart.__table__
    own = connection.scalar(
        select(table.c.part).where(table.c.char == char, table.c.radical.is_(True)).order_by(table.c.id).limit(1)
    )
    if own is not None:
        return own
    used = connection.scalar(select(table.c.id).where(table.c.part == char, table.c.radical.is_(True)).limit(1))
    return char if used is not None else None


def part_groups(char: str, connection: Connection, wordbook: Wordbook) -> list[PartGroup]:
    """구성 요소가 같은 한자. 이 한자를 부품으로 쓰는 한자가 먼저이고, 그 뒤는 이 한자의 부품마다 한 묶음이다."""
    table = DictKanjiPart.__table__
    own = connection.execute(select(table).where(table.c.char == char).order_by(table.c.id)).all()
    has_phon = any(row.phon for row in own)
    keys = [char, *(row.part for row in own)]
    users: dict[str, set[str]] = defaultdict(set)
    strokes: dict[str, int] = {row.part: row.strokes for row in own}
    for row in connection.execute(select(table).where(table.c.part.in_(keys))):
        users[row.part].add(row.char)
        strokes[row.part] = max(row.strokes, strokes.get(row.part, 0))
    known = wordbook({member for key in keys for member in users[key] | {key}})

    groups = []
    for key, row in zip(keys, [None, *own], strict=True):
        members = (users[key] | {key}) & known
        if not users[key] or strokes[key] < PART_MIN_STROKES or len(members | {char}) > PART_LIMIT:
            continue
        if row is None:
            role = None
        elif row.phon:
            role = "소리"
        else:
            # 부수가 뜻 부분인 것은 소리 부분이 따로 있는 한자에서다.
            role = "뜻" if row.radical and has_phon else None
        if members - {char}:
            groups.append(PartGroup(key, role, sorted(members - {char})))
    return groups


def main() -> None:
    parser = argparse.ArgumentParser(description="사전에서 한자의 부품과 형태가 비슷한 한자를 찾습니다. 단어장으로 거르지 않습니다.")
    parser.add_argument("char", metavar="한자")
    args = parser.parse_args()
    try:
        with open_dictionary() as connection:
            if not has_relations(connection):
                parser.exit(1, "사전에 한자 관계가 없습니다. python -m yomori.kanjirel.load를 실행하세요.\n")
            similar = similar_chars(args.char, connection)
            # 단어장으로 거르지 않으므로 묶음의 크기도 재지 않는다.
            table = DictKanjiPart.__table__
            own = connection.execute(select(table).where(table.c.char == args.char).order_by(table.c.id)).all()
            users = {
                key: sorted(connection.scalars(select(table.c.char).where(table.c.part == key)))
                for key in [args.char, *(row.part for row in own)]
            }
    except FileNotFoundError as exc:
        parser.exit(1, f"{exc}\n")
    print("형태가 비슷한 한자: " + " ".join(similar))
    print("부품: " + ", ".join(
        row.part + f"({row.strokes}획" + (", 소리" if row.phon else "") + (", 부수" if row.radical else "") + ")"
        for row in own
    ))
    for key, chars in users.items():
        if chars:
            print(f"{key}을 쓰는 한자 {len(chars)}: " + " ".join(chars[:30]) + (" …" if len(chars) > 30 else ""))


if __name__ == "__main__":
    main()

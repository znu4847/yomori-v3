"""지금의 단어장에서 두 묶음이 어떻게 나오는지 보여 준다. 선(`lookup.py`의 값)을 고쳤을 때 돌린다. 아무것도 고치지 않는다."""
import argparse
import random
from collections import Counter

from sqlalchemy import select
from sqlalchemy.orm import Session

from yomori.db import make_engine
from yomori.jmdict.lookup import open_dictionary
from yomori.kanjirel.lookup import has_relations, part_groups, similar_chars
from yomori.models import Kanji


def _spread(sizes: list[int]) -> str:
    return ", ".join(f"{size}자 {count}" for size, count in sorted(Counter(sizes).items()))


def main() -> None:
    parser = argparse.ArgumentParser(description="등록 한자의 형태가 비슷한 한자와 구성 요소가 같은 한자를 센다.")
    parser.add_argument("--examples", type=int, default=20, metavar="N", help="관계마다 보여 줄 예의 수")
    parser.add_argument("--seed", type=int, default=17, help="예를 고르는 씨앗")
    parser.add_argument("--all", action="store_true", help="예를 고르지 않고 모두 보여 준다")
    args = parser.parse_args()

    engine = make_engine()
    try:
        with Session(engine) as session, open_dictionary() as connection:
            if not has_relations(connection):
                parser.exit(1, "사전에 한자 관계가 없습니다. python -m yomori.kanjirel.load를 실행하세요.\n")
            known = set(session.scalars(select(Kanji.char)))
            registered = list(session.scalars(
                select(Kanji.char).where(Kanji.status == "등록").order_by(Kanji.book_id, Kanji.id)
            ))
            similar = {char: [other for other in similar_chars(char, connection) if other in known] for char in registered}
            parts = {char: part_groups(char, connection, lambda chars: known & set(chars)) for char in registered}
    except FileNotFoundError as exc:
        parser.exit(1, f"{exc}\n")
    finally:
        engine.dispose()

    def examples(having: list[str]) -> list[str]:
        if args.all:
            return having
        return sorted(random.Random(args.seed).sample(having, min(args.examples, len(having))), key=registered.index)

    print(f"등록 한자 {len(registered)}자, 단어장의 한자 {len(known)}자")

    having = [char for char in registered if similar[char]]
    print(f"\n형태가 비슷한 한자가 있는 한자 {len(having)}자")
    print("한자마다 보이는 수: " + _spread([len(similar[char]) for char in having]))
    for char in examples(having):
        print(f"  {char}: {''.join(similar[char])}")

    having = [char for char in registered if parts[char]]
    print(f"\n구성 요소가 같은 한자가 있는 한자 {len(having)}자")
    print("묶음의 크기: " + _spread([len(group.chars) for char in having for group in parts[char]]))
    print("한자마다 묶음의 수: " + _spread([len(parts[char]) for char in having]))
    print("한자마다 보이는 수: " + _spread([sum(len(group.chars) for group in parts[char]) for char in having]))
    for char in examples(having):
        print(f"  {char}: " + " | ".join(
            group.part + (f"({group.role})" if group.role else "") + " " + "".join(group.chars) for group in parts[char]
        ))


if __name__ == "__main__":
    main()

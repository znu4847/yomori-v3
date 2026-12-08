"""지금의 단어장에서 소리가 비슷한 한자가 어떻게 나오는지 보여 준다. 아무것도 고치지 않는다."""
import argparse
import random
from collections import Counter

from sqlalchemy import select
from sqlalchemy.orm import Session

from yomori.db import make_engine
from yomori.jmdict.lookup import open_dictionary
from yomori.kanjisound.lookup import has_sounds, sound_groups
from yomori.kanjisound.models import DictKanjiSound
from yomori.models import Kanji


def _spread(sizes: list[int]) -> str:
    return ", ".join(f"{size}자 {count}" for size, count in sorted(Counter(sizes).items()))


def main() -> None:
    parser = argparse.ArgumentParser(description="등록 한자의 소리가 비슷한 한자를 센다.")
    parser.add_argument("--examples", type=int, default=20, metavar="N", help="보여 줄 예의 수")
    parser.add_argument("--seed", type=int, default=30, help="예를 고르는 씨앗")
    parser.add_argument("--all", action="store_true", help="예를 고르지 않고 모두 보여 준다")
    parser.add_argument("chars", nargs="*", metavar="한자", help="이 한자들만 보여 준다")
    args = parser.parse_args()

    engine = make_engine()
    try:
        with Session(engine) as session, open_dictionary() as connection:
            if not has_sounds(connection):
                parser.exit(1, "사전에 음부가 없습니다. python -m yomori.kanjisound.load를 실행하세요.\n")
            known = set(session.scalars(select(Kanji.char)))
            registered = list(session.scalars(
                select(Kanji.char).where(Kanji.status == "등록").order_by(Kanji.book_id, Kanji.id)
            ))
            order = {char: index for index, char in enumerate(session.scalars(
                select(Kanji.char).order_by(Kanji.status == "임시", Kanji.book_id, Kanji.id)
            ))}
            source = dict(connection.execute(select(DictKanjiSound.char, DictKanjiSound.source)).all())
            targets = args.chars or registered
            groups = {char: sound_groups(char, connection, lambda chars: known & set(chars)) for char in targets}
    except FileNotFoundError as exc:
        parser.exit(1, f"{exc}\n")
    finally:
        engine.dispose()

    def line(char: str) -> str:
        return f"  {char}: " + " | ".join(
            f"{group.phonetic}({'・'.join(group.readings)}) "
            + "".join(sorted(group.chars, key=lambda other: order.get(other, 0)))
            + (f" [{''.join(group.others)}]" if group.others else "")
            for group in groups[char]
        ) + (" *KanjiVG" if source.get(char) == "kanjivg" else "")

    if args.chars:
        for char in targets:
            print(line(char))
        return

    print(f"등록 한자 {len(registered)}자, 단어장의 한자 {len(known)}자")
    print(f"음부가 있는 등록 한자: Kanjium {sum(source.get(char) == 'kanjium' for char in registered)}자, "
          f"KanjiVG의 부품에서 고른 것 {sum(source.get(char) == 'kanjivg' for char in registered)}자")
    having = [char for char in registered if groups[char]]
    with_words = [char for char in having if any(group.chars for group in groups[char])]
    print(f"\n소리가 비슷한 한자가 있는 한자 {len(having)}자 (단어장의 한자가 있는 것 {len(with_words)}자, "
          f"사전에만 있는 한자뿐인 것 {len(having) - len(with_words)}자)")
    print("묶음의 크기(단어장): " + _spread([len(group.chars) for char in having for group in groups[char]]))
    print("묶음의 크기(모두): " + _spread([len(group.chars) + len(group.others) for char in having for group in groups[char]]))
    print("한자마다 묶음의 수: " + _spread([len(groups[char]) for char in having]))
    chosen = having if args.all else sorted(
        random.Random(args.seed).sample(having, min(args.examples, len(having))), key=registered.index
    )
    print("예 (괄호는 맞은 음독, [ ]는 사전에만 있는 상용한자)")
    for char in chosen:
        print(line(char))


if __name__ == "__main__":
    main()

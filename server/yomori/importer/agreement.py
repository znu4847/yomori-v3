"""코드의 읽기 종류 판별을 카드의 섹션으로 이미 정해진 연결과 대조한다.

판별을 고칠 때마다 돌린다. `python -m yomori.importer.agreement`
정답은 카드에 적힌 단어의 연결(`card_order`가 있는 것)이다. 갈래마다 따로 잰다.
98% 아래인 갈래는 끄고 에이전트에게 넘긴다(`specs/workflow.md`의 3단계).

정답이 있는 것은 자기 카드에 적힌 단어뿐이다. 사전 후보가 실제로 쓰이는 곳(남의 카드에 적힌 단어 속의
임시 한자)에는 정답이 없어서, 등록 한자에 카드가 없다고 치고 사전의 음과 훈만으로 정해 본 값으로 어림한다.
"""
import argparse
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.engine import Connection
from sqlalchemy.orm import Session

from yomori.db import make_engine
from yomori.importer.cards import guess_reading_types, load_readings, reading_candidates
from yomori.importer.readings import Reading, infer_reading_types
from yomori.jmdict.lookup import open_dictionary
from yomori.kanjidic.lookup import lookup_kanji
from yomori.models import Kanji, Word, WordKanji


@dataclass
class Branch:
    name: str
    agreed: int = 0
    wrong: list[str] = field(default_factory=list)
    undecided: int = 0
    dropped: int = 0  # 그대로 맞는 쪽과 바뀐 꼴까지 넣은 쪽이 어긋나 정하지 않은 것

    @property
    def decided(self) -> int:
        return self.agreed + len(self.wrong)

    @property
    def rate(self) -> float | None:
        return self.agreed / self.decided * 100 if self.decided else None

    def add(self, got: str | None, truth: str, label: str) -> None:
        if got is None:
            self.undecided += 1
        elif got == truth:
            self.agreed += 1
        else:
            self.wrong.append(f"{label} 코드 {got} / 카드 {truth}")


def measure(session: Session, connection: Connection) -> list[Branch]:
    kanji = {row.char: row for row in session.scalars(select(Kanji))}
    cards = load_readings(session)
    dictionary = lookup_kanji(kanji, connection)
    base = reading_candidates(kanji, cards, dictionary)
    branches = [
        Branch("카드의 음과 훈이 그대로 맞음"), Branch("소리가 바뀐 꼴 (카드의 후보에)"),
        Branch("한자 사전의 음과 훈이 그대로 맞음"), Branch("소리가 바뀐 꼴 (사전의 후보에)"),
        Branch("등록 한자에 사전의 후보를 더함 (끔)"),
    ]
    card, card_changed, from_dict, dict_changed, card_plus_dict = branches

    rows = session.execute(
        select(Word.surface, Word.reading, WordKanji.position, WordKanji.reading_type, Kanji.char)
        .join(WordKanji, WordKanji.word_id == Word.id).join(Kanji, Kanji.id == WordKanji.kanji_id)
        .where(WordKanji.card_order.is_not(None)).order_by(WordKanji.id)
    )
    for surface, reading, position, truth, char in rows:
        index = position - 1
        label = f"{surface} {reading} [{char}]"

        def judge(readings: dict[str, list[Reading]], exact_branch: Branch, changed_branch: Branch) -> str | None:
            """넣기와 같은 순서로 정해 보고, 그대로 맞은 것과 바뀐 꼴로 맞은 것을 갈라 센다."""
            exact = infer_reading_types(surface, reading, readings).get(index)
            final = guess_reading_types(surface, reading, readings).get(index)
            if exact is None:
                changed_branch.add(final, truth, label)
            elif final is None:
                exact_branch.dropped += 1
            else:
                exact_branch.add(final, truth, label)
            return final

        if judge(base, card, card_changed) is None and char in dictionary:
            both = {**base, char: [*cards.get(char, []), *dictionary[char].readings]}
            card_plus_dict.add(guess_reading_types(surface, reading, both).get(index), truth, label)
        if char in dictionary:
            # 이 한자에 카드가 없다고 치고 한자 사전의 음과 훈만으로 정해 본다.
            judge({**base, char: dictionary[char].readings}, from_dict, dict_changed)
    return branches


def main() -> None:
    parser = argparse.ArgumentParser(description="읽기 종류 판별의 일치율을 잰다.")
    parser.add_argument("--wrong", type=int, default=10, metavar="N", help="갈래마다 보여 줄 틀린 것의 수")
    args = parser.parse_args()
    engine = make_engine()
    try:
        with Session(engine) as session, open_dictionary() as connection:
            branches = measure(session, connection)
    finally:
        engine.dispose()
    for branch in branches:
        rate = "-" if branch.rate is None else f"{branch.rate:.2f}%"
        print(
            f"{branch.name}: 정한 것 {branch.decided}, 일치 {branch.agreed}, "
            f"불일치 {len(branch.wrong)}, 정하지 못한 것 {branch.undecided}, "
            f"어긋나 정하지 않은 것 {branch.dropped}, 일치율 {rate}"
        )
        for line in branch.wrong[:args.wrong]:
            print(f"  {line}")


if __name__ == "__main__":
    main()

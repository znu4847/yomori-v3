"""단어장에 없는 비슷한 말·반대말(명세 "화면/v3 단어 상세").

관련어를 찾는 에이전트가 후보 밖에서 떠올린 동의어·유의어·반의어(`others`)를 그 단어에 남긴다. 단어장에 같은 표기와
읽기의 단어가 있으면 남기지 않고 관련어로 잇는다. 남긴 단어가 나중에 단어장에 들어오면(넣기의 `save_words`) 그때
관련어로 잇고 남긴 줄은 지운다.

사전의 참조와 반의어(`yomori.jmdict.refs`)도 단어장에 없는 것은 같은 줄로 남긴다(출처 "사전", 종류 참조나 반의). 사전이 가리킨
것은 에이전트가 판단하지 않았으므로 단어장에 들어와도("단어장에 넣기"로 넣어도) 저절로 잇지 않고 줄만 지운다. 그 단어는
관련어의 후보(`find_related`, 넣기의 관련어 작업)에 들고 에이전트가 종류를 정한다. 에이전트가 같은 단어를 다시 대면 그 판단으로
바꾼다.
"""
import argparse
from collections.abc import Iterable

from sqlalchemy import select
from sqlalchemy.engine import Connection
from sqlalchemy.orm import Session

from yomori import values
from yomori.importer.readings import hiragana, kana_only
from yomori.models import Word, WordOutside

# 단어마다, 한 번의 판단에서 셋까지(관련어 작업의 others와 같다)
PER_WORD = 3


def plain(surface: str) -> bool:
    """단어 하나의 표기로 남길 수 있는가. 띄어쓰기나 경로를 나누는 글자(/, \\)가 없고 점으로 시작하지 않는다.
    "단어장에 넣기"가 표기로 노트 이름을 짓기 때문이다(`yomori.api.outside`)."""
    return bool(surface) and not surface.startswith(".") and not any(
        char.isspace() or char in "/\\" for char in surface
    )


def same_word(session: Session, surface: str, reading: str) -> Word | None:
    """단어장에서 표기가 같고 읽기가 (히라가나로 바꿔) 같은 단어. 여럿이면 나중에 들어온 것."""
    reading = hiragana(reading)
    for word in session.scalars(select(Word).where(Word.surface == surface).order_by(Word.id.desc())):
        if hiragana(word.reading) == reading:
            return word
    return None


def keep(
    session: Session, word: Word, surface: str, reading: str, kind: str, *, source: str, run_id: int | None,
) -> str:
    """후보 밖에서 떠오른 단어 하나. 단어장에 있으면 관련어로 잇고 `linked`, 없으면 남기고 `kept`,
    그 단어 자신이거나 이미 남긴 것이면 `same`이다. 이미 남긴 것의 종류는 바꾸지 않는다(처음 판단을 둔다).
    단어장에 없고 넣을 수도 없는 것(읽기가 가나가 아니다, 표기가 `plain`이 아니다)은 남기지 않고 `invalid`다."""
    from yomori.agent.relate import link

    if kind not in values.WORD_RELATION_KIND or source not in values.OUTSIDE_SOURCE:  # 에이전트의 판단만 받는다
        raise ValueError(f"종류나 출처가 틀렸다: {kind}, {source}")
    surface, reading = surface.strip(), hiragana("".join(reading.split()))
    if not surface or not reading:
        raise ValueError("표기와 읽기가 있어야 한다")
    if surface == word.surface and reading == hiragana(word.reading):
        return "same"
    other = same_word(session, surface, reading)
    if other is not None:
        if other.id == word.id:
            return "same"
        link(session, word.id, other.id, kind, None, judged=False)
        return "linked"
    if not kana_only(reading) or not plain(surface):
        return "invalid"
    exists = session.scalar(select(WordOutside).where(
        WordOutside.word_id == word.id, WordOutside.surface == surface, WordOutside.reading == reading,
    ))
    if exists is not None:
        # 사전이 가리키기만 한 것을 에이전트가 판단했으면 그 판단으로 바꾼다
        if exists.source == "사전" and source == "에이전트":
            exists.kind, exists.source, exists.run_id = kind, source, run_id
            session.flush()
            return "kept"
        return "same"
    session.add(WordOutside(word_id=word.id, surface=surface, reading=reading, kind=kind, source=source, run_id=run_id))
    session.flush()
    return "kept"


def settle(session: Session, words: Iterable[Word]) -> int:
    """단어장에 막 들어온 단어와 같은 표기·읽기로 남겨 둔 줄을 관련어로 잇고 지운다. 이은 수."""
    from yomori.agent.relate import link

    by_surface: dict[str, list[Word]] = {}
    for word in words:
        by_surface.setdefault(word.surface, []).append(word)
    if not by_surface:
        return 0
    linked = 0
    for row in session.scalars(select(WordOutside).where(WordOutside.surface.in_(by_surface)).order_by(WordOutside.id)):
        match = next((word for word in by_surface[row.surface] if hiragana(word.reading) == row.reading), None)
        if match is None:
            continue
        # 사전이 가리킨 것은 잇지 않는다. 관련어의 후보로 에이전트가 정한다
        if match.id != row.word_id and row.source == "에이전트":
            link(session, row.word_id, match.id, row.kind, None, judged=False)
            linked += 1
        session.delete(row)
    session.flush()
    return linked


def from_dictionary(session: Session, connection: Connection, words: Iterable[Word]) -> int:
    """단어마다 사전의 참조와 반의어 가운데 단어장에 없는 것을 남긴다. 단어장에 있는 것은 남기지 않는다(관련어의 후보다).
    이미 남긴 것(에이전트가 남긴 것도)은 그대로 둔다. 남긴 수."""
    from yomori.jmdict.refs import references

    kept = 0
    for word in words:
        for kind, surface, reading in references(connection, word.surface, word.reading):
            reading = hiragana(reading)
            if not plain(surface) or not kana_only(reading) or same_word(session, surface, reading) is not None:
                continue
            if session.scalar(select(WordOutside.id).where(
                WordOutside.word_id == word.id, WordOutside.surface == surface, WordOutside.reading == reading,
            )) is not None:
                continue
            session.add(WordOutside(word_id=word.id, surface=surface, reading=reading, kind=kind, source="사전"))
            kept += 1
    session.flush()
    return kept


def main() -> None:
    """이미 단어장에 있는 단어 모두에 사전의 참조와 반의어를 남긴다. 사전을 `dict_ref`가 있는 것으로 다시 만든 뒤 한 번 돌린다.
    몇 번 돌려도 같은 줄이 늘지 않는다."""
    from yomori.db import make_engine
    from yomori.jmdict.lookup import open_dictionary
    from yomori.jmdict.refs import has_refs

    argparse.ArgumentParser(description="단어장의 단어에 사전의 참조와 반의어(단어장에 없는 것)를 남깁니다.").parse_args()
    with Session(make_engine()) as session, open_dictionary() as connection:
        if not has_refs(connection):
            raise SystemExit("사전에 참조가 없습니다. python -m yomori.jmdict.load로 사전을 다시 만드세요.")
        words = list(session.scalars(select(Word).order_by(Word.id)))
        kept = from_dictionary(session, connection, words)
        session.commit()
    print(f"단어 {len(words):,}개에 사전의 참조와 반의어 {kept:,}줄을 남겼습니다.")


if __name__ == "__main__":
    main()

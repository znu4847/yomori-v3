"""단어장에 없는 비슷한 말·반대말(명세 "화면/v3 단어 상세").

관련어를 찾는 에이전트가 후보 밖에서 떠올린 동의어·유의어·반의어(`others`)를 그 단어에 남긴다. 단어장에 같은 표기와
읽기의 단어가 있으면 남기지 않고 관련어로 잇는다. 남긴 단어가 나중에 단어장에 들어오면(넣기의 `save_words`) 그때
관련어로 잇고 남긴 줄은 지운다.
"""
from collections.abc import Iterable

from sqlalchemy import select
from sqlalchemy.orm import Session

from yomori import values
from yomori.importer.readings import hiragana, kana_only
from yomori.models import Word, WordOutside

# 단어마다, 한 번의 판단에서 셋까지(관련어 작업의 others와 같다)
PER_WORD = 3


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
    단어장에 없고 넣을 수도 없는 것(읽기가 가나가 아니다, 표기에 띄어쓰기가 있다)은 남기지 않고 `invalid`다."""
    from yomori.agent.relate import link

    if kind not in values.WORD_RELATION_KIND or source not in values.OUTSIDE_SOURCE:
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
    if not kana_only(reading) or any(char.isspace() for char in surface):
        return "invalid"
    exists = session.scalar(select(WordOutside.id).where(
        WordOutside.word_id == word.id, WordOutside.surface == surface, WordOutside.reading == reading,
    ))
    if exists is not None:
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
        if match.id != row.word_id:
            link(session, row.word_id, match.id, row.kind, None, judged=False)
            linked += 1
        session.delete(row)
    session.flush()
    return linked

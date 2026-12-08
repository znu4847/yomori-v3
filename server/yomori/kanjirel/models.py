from sqlalchemy.orm import Mapped, mapped_column

from yomori.jmdict.models import DictionaryBase


class DictKanjiPart(DictionaryBase):
    # KanjiVG에서 한자가 맨 위에서 갈라지는 부품 하나. 清이면 氵와 青의 두 줄이다.
    __tablename__ = "dict_kanji_part"

    id: Mapped[int] = mapped_column(primary_key=True)
    char: Mapped[str] = mapped_column(index=True)
    part: Mapped[str] = mapped_column(index=True)
    phon: Mapped[bool]
    radical: Mapped[bool]
    strokes: Mapped[int]


class DictKanjiSimilar(DictionaryBase):
    # 자료에 적힌 방향 그대로의 한 쌍. 찾을 때 양쪽으로 본다.
    __tablename__ = "dict_kanji_similar"

    id: Mapped[int] = mapped_column(primary_key=True)
    char: Mapped[str] = mapped_column(index=True)
    other: Mapped[str] = mapped_column(index=True)
    source: Mapped[str]
    score: Mapped[float | None]

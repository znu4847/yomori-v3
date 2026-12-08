from sqlalchemy import JSON
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class DictionaryBase(DeclarativeBase):
    pass


class DictForm(DictionaryBase):
    __tablename__ = "dict_form"

    id: Mapped[int] = mapped_column(primary_key=True)
    surface: Mapped[str] = mapped_column(index=True)
    reading: Mapped[str]
    common: Mapped[bool]
    entry_id: Mapped[str] = mapped_column(index=True)
    is_kanji: Mapped[bool]
    # 표기 하나의 태그(rK, oK, sK, ateji…). 한자 표기의 줄은 한자 표기의, 가나의 줄은 가나 표기의 것이다(39).
    # 39 전에 만든 사전에는 이 열이 없다. 이 열을 읽지 않는 곳은 열을 골라 읽는다.
    tags: Mapped[list[str]] = mapped_column(JSON, default=list)


class DictSense(DictionaryBase):
    __tablename__ = "dict_sense"

    id: Mapped[int] = mapped_column(primary_key=True)
    entry_id: Mapped[str] = mapped_column(index=True)
    pos: Mapped[list[str]] = mapped_column(JSON)
    glosses: Mapped[list[str]] = mapped_column(JSON)
    applies_to_kanji: Mapped[list[str]] = mapped_column(JSON)
    applies_to_kana: Mapped[list[str]] = mapped_column(JSON)


class DictMeta(DictionaryBase):
    __tablename__ = "dict_meta"

    id: Mapped[int] = mapped_column(primary_key=True)
    version: Mapped[str]
    dict_date: Mapped[str]
    tags: Mapped[dict[str, str]] = mapped_column(JSON)


class DictKanji(DictionaryBase):
    # KANJIDIC2의 한자 하나. 훈은 사전의 꼴 그대로다(`たた.く`, `-び`).
    __tablename__ = "dict_kanji"

    char: Mapped[str] = mapped_column(primary_key=True)
    on: Mapped[list[str]] = mapped_column(JSON)
    kun: Mapped[list[str]] = mapped_column(JSON)
    korean: Mapped[list[str]] = mapped_column(JSON)

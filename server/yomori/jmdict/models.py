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


class DictRef(DictionaryBase):
    # 뜻 하나가 가리키는 다른 단어: 참조(xref)와 반의어(ant). 원본의 꼴 그대로 표기, 읽기(없을 수 있다)를 둔다.
    # 그 뜻이 특정 표기나 읽기에만 쓰이면 applies_to_*에 그것이 든다("*"는 모두). 없는 사전(옛 사본)도 있다
    __tablename__ = "dict_ref"

    id: Mapped[int] = mapped_column(primary_key=True)
    entry_id: Mapped[str] = mapped_column(index=True)
    kind: Mapped[str]
    text: Mapped[str] = mapped_column(index=True)
    reading: Mapped[str | None]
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

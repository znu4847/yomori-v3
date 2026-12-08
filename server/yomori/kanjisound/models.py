from sqlalchemy import JSON
from sqlalchemy.orm import Mapped, mapped_column

from yomori.jmdict.models import DictionaryBase


class DictKanjiSound(DictionaryBase):
    # 한자 하나의 음부와 음독. 清이면 음부 青, 음독 セイ, ショウ다. 음부가 없는 한자도 음독을 보려고 넣는다.
    __tablename__ = "dict_kanji_sound"

    char: Mapped[str] = mapped_column(primary_key=True)
    # 음부. Kanjium에 적힌 것(`kanjium`), 없으면 KanjiVG의 부품에서 코드가 고른 것(`kanjivg`)이다.
    phonetic: Mapped[str | None] = mapped_column(index=True)
    source: Mapped[str | None]
    # 상용한자는 상용 음독, 아니면 Kanjium의 음독 전부, Kanjium에 없으면 KANJIDIC2의 음독이다.
    on: Mapped[list[str]] = mapped_column(JSON)
    jouyou: Mapped[bool]
    # Kanjium의 빈도(작을수록 흔하다). 사전에만 있는 한자를 놓는 순서다.
    frequency: Mapped[int | None]

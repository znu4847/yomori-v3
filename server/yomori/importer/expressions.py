"""표현 노트에서 온 단어의 붙는 꼴, 예문, 비슷한 것을 넣는다. 규칙은 `specs/workflow.md`의 "표현"에 있다.

표현은 단어로 넣는다. 표기, 읽기, 뜻, 카테고리는 어휘 노트의 단어와 같은 길(`importer/words.py`)로 들어가고,
여기서는 블록에만 있는 것을 더한다.
"""
import re
from typing import TYPE_CHECKING

from sqlalchemy import select
from sqlalchemy.orm import Session

from yomori.importer.parse import GAP, without_gaps
from yomori.importer.readings import is_kana, is_kanji
from yomori.importer.report import ImportReport
from yomori.models import Example, Word, WordRelation
from yomori.values import EXPRESSION_SOURCES

if TYPE_CHECKING:
    from yomori.importer.words import NoteExpression

EXPRESSION_SOURCE = "표현 노트"
# 화면에서 표현으로 넣은 단어의 출처. 노트에 적지 않는다(`yomori/intake/expression.py`).
SCREEN_EXPRESSION_SOURCE = "표현 입력"
SIMILAR_KIND = "유의"
PARENTHETICAL = re.compile(r"\([^()（）]*\)|（[^()（）]*）")


def is_expression(word: Word) -> bool:
    """표현인가. 표현 노트에 적었거나 화면에서 표현으로 넣은 단어다. 표현인지는 출처로만 가린다."""
    return is_expression_source(word.source)


def is_expression_source(source: str | None) -> bool:
    return source in EXPRESSION_SOURCES


def lookup_surface(surface: str) -> str:
    """사전에서 찾을 표기. 빈자리(`〜`)를 뺀다. 문형은 사전에 없는 것이 보통이다."""
    return without_gaps(surface) or surface


def example_form(surface: str, sentence: str) -> str:
    """예문에서 그 표현이 차지하는 글자. 화면이 파랗게 보여 줄 자리다. 찾지 못하면 빈 글이다.

    빈자리로 나뉜 조각 가운데 가장 긴 것을 찾는다. 활용해서 그대로 없으면 끝의 히라가나를 하나 떼어 본다
    (`足を引っ張る` → `足を引っ張りたくない`의 `足を引っ張`).
    """
    pieces = sorted((piece for piece in surface.split(GAP) if piece), key=len, reverse=True)
    for piece in pieces:
        if piece in sentence:
            return piece
        if len(piece) > 2 and is_kana(piece[-1]) and piece[:-1] in sentence:
            return piece[:-1]
    return ""


def sync_examples(session: Session, word: Word, examples: list[tuple[str, str]], report: ImportReport) -> None:
    """노트의 예문을 노트에 맞춘다. 쓴 쪽은 나다.

    - 내가 관리 화면에서 고친 예문(`edited`)은 남기고, 같은 문장을 다시 넣지 않는다
    - 노트에 예문이 있으면 에이전트의 예문은 지운다. 노트의 예문이 그 표현의 예문이다
    - 관리 화면에서 내가 새로 만든 예문(노트의 순서가 없는 것)은 건드리지 않는다
    """
    if word.id is None:
        session.flush()
    rows = list(session.scalars(select(Example).where(Example.word_id == word.id).order_by(Example.id)))
    from_note = [row for row in rows if row.note_order is not None]
    kept = [row for row in from_note if row.edited]
    if kept and [(row.sentence, row.korean) for row in kept] != examples:
        report.keep("example", str(word), "노트의 예문: " + " | ".join(sentence for sentence, _ in examples))
    wanted = [(sentence, korean) for sentence, korean in examples if sentence not in {row.sentence for row in kept}]
    current = [(row.sentence, row.korean) for row in from_note if not row.edited]
    agent = [row for row in rows if row.note_order is None and row.written_by == "에이전트" and not row.edited]
    if current == wanted and not (examples and agent):
        return
    for row in from_note:
        if not row.edited:
            session.delete(row)
    if examples:
        for row in agent:
            session.delete(row)
    session.flush()
    order = max((row.note_order for row in kept), default=0)
    for order, (sentence, korean) in enumerate(wanted, order + 1):
        session.add(Example(
            word=word, sentence=sentence, reading="", korean=korean, form=example_form(word.surface, sentence),
            written_by="나", note_order=order,
        ))


def keep_screen_examples(
    session: Session, word: Word, expression: "NoteExpression | None", report: ImportReport,
) -> None:
    """화면에서 넣은 표현을 표현 노트에 적었다. 노트가 이어받기 전에 화면에서 적은 예문을 지킨다.

    블록에 같은 문장이 없는 예문은 내가 따로 만든 예문(노트의 순서가 없는 것)으로 바꿔 남긴다. 블록에 있는 것은
    블록의 것이 대신한다. 붙는 꼴과 비슷한 것은 노트의 것이 된다.
    """
    if word.id is None:
        return
    written = {sentence for sentence, _ in expression.examples} if expression is not None else set()
    kept = []
    for row in session.scalars(select(Example).where(Example.word_id == word.id, Example.note_order.is_not(None))):
        if row.sentence not in written:
            row.note_order = None
            kept.append(row.sentence)
    if kept:
        report.keep("example", str(word), "화면에서 적은 예문을 남겼다: " + " | ".join(kept))
    session.flush()


def save_expression(session: Session, word: Word, expression: "NoteExpression", report: ImportReport) -> None:
    """블록에만 있는 것을 단어에 넣는다. 내가 고친 단어(`edited`)는 붙는 꼴과 비슷한 것을 덮지 않는다."""
    if word.edited:
        if (word.pattern, word.similar or []) != (expression.pattern, expression.similar):
            report.keep("word", str(word), "노트의 붙는 꼴과 비슷한 것을 넣지 않았다")
    else:
        word.pattern = expression.pattern
        word.similar = expression.similar or None
    sync_examples(session, word, expression.examples, report)


def clear_expression(session: Session, word: Word, report: ImportReport) -> None:
    """표현 노트에서 블록을 지운 단어(다른 노트에는 남았다)의 표현 칸을 비운다. 내가 고친 것은 남긴다."""
    has_notes = session.scalar(
        select(Example.id).where(Example.word_id == word.id, Example.note_order.is_not(None)).limit(1)
    ) is not None
    if word.pattern is None and not word.similar and not has_notes:
        return
    if word.edited:
        report.keep("word", str(word), "표현 노트에서 블록이 사라졌지만 붙는 꼴과 비슷한 것을 남겼다")
    else:
        word.pattern, word.similar = None, None
    sync_examples(session, word, [], report)


def similar_key(text: str) -> str:
    """비슷한 것의 표기를 단어의 표기와 견줄 꼴. 괄호 안의 설명과 빈자리를 뺀다."""
    reduced = text
    while (stripped := PARENTHETICAL.sub("", reduced)) != reduced:
        reduced = stripped
    return without_gaps("".join(char for char in reduced if is_kana(char) or is_kanji(char) or char in "々" + GAP))


def link_similar(session: Session) -> int:
    """비슷한 것에 적힌 표현이 단어장에 있으면 유의 관계로 잇는다. 이은 수를 돌려준다.

    넣을 때마다 표현 전체를 본다. 그래서 나중에 그 표현이 들어오면 그때 이어진다.
    - 표기가 같은 단어에 잇는다. 빈자리(`〜`)는 빼고 견준다. 표기가 같은 단어가 여럿이면 모두에 잇는다
    - 이미 이어진 짝(종류를 가리지 않는다)에는 더하지 않는다. 에이전트가 만든 줄은 내가 만든 것으로 바꾼다.
      내가 정한 관계이므로 에이전트의 관계 찾기가 그 짝을 덮지 않게 하려는 것이다
    - 노트에서 지운 것의 관계는 지우지 않는다
    """
    words = list(session.scalars(select(Word).where(Word.similar.is_not(None)).order_by(Word.id)))
    if not words:
        return 0
    by_key: dict[str, list[int]] = {}
    for word_id, surface in session.execute(select(Word.id, Word.surface).order_by(Word.id)):
        by_key.setdefault(similar_key(surface), []).append(word_id)
    relations = {
        (row.word_a_id, row.word_b_id): row for row in session.scalars(select(WordRelation).order_by(WordRelation.id))
    }
    made = 0
    for word in words:
        for text in word.similar or []:
            for other in by_key.get(similar_key(text), []) if similar_key(text) else []:
                if other == word.id:
                    continue
                pair = (min(word.id, other), max(word.id, other))
                row = relations.get(pair)
                if row is None:
                    row = relations[pair] = WordRelation(
                        word_a_id=pair[0], word_b_id=pair[1], kind=SIMILAR_KIND, created_by="나",
                    )
                    session.add(row)
                    made += 1
                elif row.created_by == "에이전트" and not row.edited:
                    row.created_by = "나"
    session.flush()
    return made

from collections import defaultdict
from dataclasses import dataclass, field
from json import dumps

from sqlalchemy import select
from sqlalchemy.engine import Connection
from sqlalchemy.orm import Session

from yomori import outside
from yomori.importer.expressions import (
    SCREEN_EXPRESSION_SOURCE, clear_expression, is_expression, keep_screen_examples, lookup_surface, save_expression,
)
from yomori.importer.parse import Card, Notes, WordLine, fingerprint, unique_glosses
from yomori.importer.readings import hiragana
from yomori.importer.report import ImportReport
from yomori.jmdict.lookup import Candidate, lookup_with_connection
from yomori.jmdict.pos import pos_names
from yomori.models import Word, WordGloss, make_gloss_key
from yomori.review import DICTIONARY_READING, NO_GLOSS, drop_open, suspect

WordKey = tuple[str, str]


@dataclass
class Source:
    name: str
    card: Card | None = None
    category: str | None = None
    lines: list[WordLine] = field(default_factory=list)
    # 표현 노트인가. 표현 노트의 이름은 `표현/문형`이다.
    expression: bool = False

    @property
    def format(self) -> str:
        """항목의 종류. 방식과 함께 길을 정한다(`yomori/routes.py`)."""
        return "kanji_card" if self.card else "expression" if self.expression else "vocab"

    @property
    def filename(self) -> str:
        return self.name.rsplit("/", 1)[-1]

    @property
    def glosses(self) -> list[str]:
        return unique_glosses(gloss for line in self.lines for gloss in line.glosses)


@dataclass
class ImportedWord:
    word: Word
    sources: dict[str, Source]
    glosses: list[str]
    dictionary: list[Candidate]
    match: Candidate | None


def collect_words(notes: Notes) -> dict[WordKey, dict[str, Source]]:
    groups: dict[WordKey, dict[str, Source]] = defaultdict(dict)
    for card in notes.cards:
        for line in card.words:
            sources = groups[line.surface, line.reading]
            sources.setdefault(card.char, Source(card.char, card=card)).lines.append(line)
    for note in notes.vocabulary:
        name = note.file.removesuffix(".md")
        for line in note.words:
            sources = groups[line.surface, line.reading]
            sources.setdefault(name, Source(name, category=note.category)).lines.append(line)
    for note in notes.expressions:
        name = note.file.removesuffix(".md")
        for line in note.words:
            sources = groups[line.surface, line.reading]
            sources.setdefault(name, Source(name, category=note.category, expression=True)).lines.append(line)
    return groups


@dataclass
class NoteExpression:
    """한 표현이 적힌 블록들을 모은 것. 같은 표현을 여러 파일에 적으면 블록이 여럿이다."""
    pattern: str | None
    patterns: list[str]
    examples: list[tuple[str, str]]
    similar: list[str]

    def dump(self) -> list:
        return [self.patterns, [list(example) for example in self.examples], self.similar]


def note_expression(sources: dict[str, Source]) -> NoteExpression | None:
    blocks = [line.expression for source in sources.values() for line in source.lines if line.expression]
    if not blocks:
        return None
    patterns = list(dict.fromkeys(block.pattern.value for block in blocks if block.pattern is not None))
    examples = list(dict.fromkeys((example.sentence, example.korean) for block in blocks for example in block.examples))
    similar = list(dict.fromkeys(item for block in blocks for item in block.similar))
    return NoteExpression(patterns[0] if patterns else None, patterns, examples, similar)


def replace_glosses(
    session: Session, word: Word, existing: list[WordGloss], glosses: list[str], report: ImportReport,
) -> list[str]:
    kept = [line for line in existing if line.edited]
    if kept:
        report.keep("word_gloss", str(word), "노트의 뜻: " + ", ".join(glosses))
    for line in existing:
        if not line.edited:
            session.delete(line)
    if len(kept) < len(existing):
        session.flush()

    kept_keys = {line.gloss_key for line in kept}
    for position, line in enumerate(kept, 1):
        line.position = position

    added = [gloss for gloss in glosses if make_gloss_key(gloss) not in kept_keys]
    session.add_all(
        WordGloss(word=word, position=position, gloss=gloss, written_by="옮겨 적음")
        for position, gloss in enumerate(added, len(kept) + 1)
    )
    return [line.gloss for line in kept] + added


def note_reasons(surface: str, sources: dict[str, Source]) -> list[str]:
    reasons = []
    for source in sources.values():
        if source.card is not None and source.name not in surface:
            reasons.append(f"카드의 한자({source.name})가 표기에 없다")
    for source in sources.values():
        if len(source.lines) > 1:
            kind = "표현 노트" if source.expression else "어휘 노트"
            label = f"카드({source.name})" if source.card else f"{kind}({source.filename})"
            reasons.append(f"같은 {label}에 두 번 적혀 있다")
    expression = note_expression(sources)
    if expression is not None and len(expression.patterns) > 1:
        reasons.append(PATTERNS_DIFFER + " / ".join(expression.patterns))
    return reasons


PATTERNS_DIFFER = "붙는 꼴이 블록마다 다르다: "


def word_source(sources: dict[str, Source]) -> str:
    """노트에서 온 단어의 출처. 카드에도 적힌 단어는 책, 표현 노트에 적힌 단어는 표현 노트다."""
    if any(source.card for source in sources.values()):
        return "책"
    if any(source.expression for source in sources.values()):
        return "표현 노트"
    return "어휘 노트"


# 코드의 검사가 올리는 후보 하나. (칸, 이유, 제안)
Suspicion = tuple[str, str, str | None]


def check_word(
    word: Word, reasons: list[str], glosses: list[str], dictionary: list[Candidate],
    match: Candidate | None,
) -> list[Suspicion]:
    """코드의 검사. 품사를 채우고, 틀려 보이는 것을 후보로 돌려준다. 값은 고치지 않는다."""
    found: list[Suspicion] = [("그 밖", reason, None) for reason in reasons]
    if not glosses:
        found.append(("뜻", NO_GLOSS, None))
    names = pos_names(match.pos) if match is not None else []
    word.pos = ", ".join(names) or None
    if match is None and dictionary:
        readings = [candidate.reading for candidate in dictionary]
        # 사전의 읽기가 하나뿐이면 그것을 제안으로 적어 둔다. 여럿이면 고르는 것은 내 몫이다.
        found.append(("읽기", DICTIONARY_READING + ", ".join(readings), readings[0] if len(readings) == 1 else None))
    return found


def raise_suspicions(session: Session, word: Word, found: list[Suspicion], glosses: list[str]) -> bool:
    """코드의 검사가 찾은 것을 후보로 올린다. 올린 것이 있으면 True다."""
    made = [
        suspect(session, word, field, reason, found_by="코드", suggestion=suggestion, glosses=", ".join(glosses))
        for field, reason, suggestion in found
    ]
    return any(fix is not None for fix in made)


def word_hash(surface: str, sources: dict[str, Source]) -> str:
    """단어의 지문. 그 단어가 적힌 모든 카드와 어휘 노트의 뜻, 노트에서 나오는 이유, 카드에 나오는가로 만든다.

    표현 노트에 적힌 단어는 붙는 꼴, 예문, 비슷한 것과 어느 노트에 적혔는가를 더한다.
    표현이 아닌 단어의 지문은 그 전과 같다.
    """
    source_glosses = list(dict.fromkeys(tuple(source.glosses) for source in sources.values()))
    reasons = note_reasons(surface, sources)
    on_card = any(source.card for source in sources.values())
    parts: list = [source_glosses, reasons, on_card]
    expression = note_expression(sources)
    if expression is not None:
        parts.append([word_source(sources), *expression.dump()])
    return fingerprint(dumps(parts, ensure_ascii=False, separators=(",", ":")))


def save_words(
    session: Session, groups: dict[WordKey, dict[str, Source]], connection: Connection,
    report: ImportReport,
) -> tuple[dict[WordKey, Word], list[ImportedWord]]:
    words = {(word.surface, word.reading): word for word in session.scalars(select(Word))}
    existing_glosses: dict[int, list[WordGloss]] = defaultdict(list)
    dictionary: dict[str, list[Candidate]] = {}
    changed = []
    review = []
    created_words = []
    loaded_glosses = False
    for (surface, reading), sources in groups.items():
        source_glosses = list(dict.fromkeys(tuple(source.glosses) for source in sources.values()))
        reasons = note_reasons(surface, sources)
        source_hash = word_hash(surface, sources)
        word = words.get((surface, reading))
        created = word is None
        if word is not None and word.source_hash == source_hash:
            report.count("word", "skipped")
            continue

        if word is None:
            word = Word(surface=surface, reading=reading, source=word_source(sources))
            session.add(word)
            words[surface, reading] = word
            created_words.append(word)
        elif not loaded_glosses:
            for line in session.scalars(select(WordGloss).order_by(WordGloss.position, WordGloss.id)):
                existing_glosses[line.word_id].append(line)
            loaded_glosses = True
        report.count("word", "created" if created else "updated")
        word.source_hash = source_hash
        glosses = unique_glosses(gloss for values in source_glosses for gloss in values)
        saved = replace_glosses(session, word, existing_glosses.get(word.id, []), glosses, report)

        # 표현은 빈자리(`〜`)를 빼고 찾는다.
        lookup = lookup_surface(surface)
        if lookup not in dictionary:
            dictionary[lookup] = lookup_with_connection(lookup, connection)
        candidates = dictionary[lookup]
        match = next((c for c in candidates if hiragana(c.reading) == hiragana(reading)), None)
        if word.edited:
            report.keep("word", str(word), "단어가 바뀌었지만 고치지 않았다")
        else:
            # 표현 노트에 적은 단어는 그 전의 출처(화면 입력, 메모, 표현 입력 등)가 무엇이었든 표현 노트의 것이다.
            # 표현인지는 출처로 가린다. 표현 입력은 어휘 노트나 카드에 적어도 표현 입력으로 남는다.
            new_source = word_source(sources)
            if word.source in ("어휘 노트", "표현 노트") or (new_source == "표현 노트" and word.source != "책"):
                if word.source == SCREEN_EXPRESSION_SOURCE and new_source == "표현 노트":
                    keep_screen_examples(session, word, note_expression(sources), report)
                word.source = new_source
            # 노트에서 바뀐 단어는 검사를 처음부터 다시 한다. 예전 값에 붙은 열린 후보는 지운다.
            if not created:
                drop_open(session, word)
            if raise_suspicions(session, word, check_word(word, reasons, glosses, candidates, match), glosses):
                review.append(word)
        expression = note_expression(sources)
        if expression is not None:
            save_expression(session, word, expression, report)
        elif not is_expression(word) and not created:
            # 블록을 지웠지만 다른 노트에 남은 단어. 표현에서 온 붙는 꼴, 비슷한 것, 노트의 예문을 비운다.
            # 화면에서 표현으로 넣은 단어(표현 입력)는 어휘 노트나 카드에 적어도 표현이고 칸을 그대로 둔다.
            clear_expression(session, word, report)
        changed.append(ImportedWord(word, sources, saved, candidates, match))

    session.flush()
    # 다른 단어에 "단어장에 없는 말"로 남겨 둔 단어가 들어왔으면 관련어로 잇는다(명세 "화면/v3 단어 상세")
    outside.settle(session, created_words)
    # 새 단어에 사전의 참조와 반의어 가운데 단어장에 없는 것을 남긴다
    outside.from_dictionary(session, connection, created_words)
    report.needs_review.extend(
        {"kind": "word", "id": word.id, "label": str(word), "note": word.review_note}
        for word in review
    )
    return words, changed

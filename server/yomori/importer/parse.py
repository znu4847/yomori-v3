import re
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from hashlib import sha256
from pathlib import Path
from typing import TypedDict
from unicodedata import category, normalize

from yomori.importer.readings import Reading, is_kana, is_kanji, kana_only
from yomori.models import make_gloss_key

WORD_SECTIONS = ("음독", "훈독", "특")
SECTIONS = (*WORD_SECTIONS, "음", "훈")
TITLE = re.compile(r"^##[^#]")
LINK = re.compile(r"\[\[([^\[\]]+)\]\]")
ON_SEPARATOR = re.compile(r" *[・,、，·･] *| +")


class Fixed(TypedDict):
    file: str
    line: int
    text: str
    fix: str


class Excluded(TypedDict):
    """표기에 한자가 없어 넣지 않은 항목. 형식 오류(`Unreadable`)와 다르다."""
    file: str
    line: int | None
    surface: str


class Unreadable(TypedDict):
    file: str
    line: int
    end_line: int
    text: str
    reason: str


@dataclass
class Line:
    number: int
    original: str
    text: str
    fixes: list[str] = field(default_factory=list)
    card_title: bool = False


@dataclass
class WordLine:
    surface: str
    reading: str
    glosses: list[str]
    section: str | None = None
    order: int | None = None
    # 노트의 자리. 파일(폴더에서 본 이름), 줄 번호, 적힌 그대로의 줄이다. 승인한 고침을 노트에 적용할 때 쓴다.
    file: str | None = None
    line: int | None = None
    raw: str | None = None
    # 표현 노트의 블록에서 읽은 단어이면 그 블록. 위의 자리는 제목 줄이다.
    expression: "Expression | None" = None


@dataclass
class Spot:
    """블록의 칸 한 줄. 줄 번호, 적힌 그대로의 줄, 읽은 값이다. 승인한 고침을 노트에 적용할 때 쓴다."""
    line: int
    raw: str
    value: str


@dataclass
class ExampleLine:
    sentence: str
    korean: str
    spot: Spot


@dataclass
class Expression:
    """표현 노트의 블록 하나. 명세 "노트 형식"의 "표현 노트"."""
    title: Spot
    reading: Spot | None = None
    glosses: list[Spot] = field(default_factory=list)
    pattern: Spot | None = None
    examples: list[ExampleLine] = field(default_factory=list)
    similar: list[str] = field(default_factory=list)


@dataclass
class Link:
    name: str
    line: int


@dataclass
class Card:
    file: str
    char: str
    book_id: str
    meaning: str | None
    words: list[WordLine] = field(default_factory=list)
    readings: list[Reading] = field(default_factory=list)
    links: list[Link] = field(default_factory=list)
    source_hash: str = ""


@dataclass
class Vocabulary:
    file: str
    category: str
    words: list[WordLine]


@dataclass
class MemoNote:
    slug: str
    original: str
    source_hash: str


@dataclass
class Notes:
    cards: list[Card] = field(default_factory=list)
    vocabulary: list[Vocabulary] = field(default_factory=list)
    expressions: list[Vocabulary] = field(default_factory=list)
    memos: list[MemoNote] = field(default_factory=list)
    categories: list[str] = field(default_factory=list)
    fixed: list[Fixed] = field(default_factory=list)
    unreadable: list[Unreadable] = field(default_factory=list)
    excluded: list[Excluded] = field(default_factory=list)

    def record_fixes(self, file: str, lines: list[Line]) -> None:
        self.fixed.extend(
            {"file": file, "line": line.number, "text": line.original, "fix": fix}
            for line in lines for fix in line.fixes
        )

    def reject(self, file: str, lines: list[Line], reason: str) -> None:
        self.unreadable.append({
            "file": file, "line": lines[0].number, "end_line": lines[-1].number,
            "text": "\n".join(line.original for line in lines), "reason": reason,
        })


def fingerprint(text: str) -> str:
    return sha256(text.encode("utf-8")).hexdigest()


def nfc(text: str) -> str:
    return normalize("NFC", text)


def named_paths(folder: Path) -> list[tuple[str, Path]]:
    return sorted((nfc(path.name), path) for path in folder.iterdir()) if folder.is_dir() else []


def read_text(path: Path) -> str:
    return path.read_bytes().decode("utf-8-sig")


def clean_lines(text: str, *, card: bool = False) -> list[Line]:
    lines = []
    for number, original in enumerate(text.replace("\r\n", "\n").split("\n"), 1):
        fixes = []

        def fix(value: str, reason: str) -> str:
            if value != cleaned:
                fixes.append(reason)
            return value

        cleaned = nfc(original)
        cleaned = fix(
            "".join(char for char in cleaned if char == "\t" or category(char) not in {"Cc", "Cf"}),
            "제어 문자",
        )
        cleaned = fix(cleaned.replace("\u3000", " "), "전각 공백").replace("\t", " ")
        if not cleaned.strip():
            continue
        card_title = card and bool(TITLE.match(cleaned.lstrip()))
        cleaned = fix(cleaned.strip(), "앞뒤 공백")
        if card_title and cleaned != "##":
            cleaned = fix("## " + cleaned[2:].lstrip(" "), "제목의 공백")
        cleaned = fix(re.sub(r" {2,}", " ", cleaned), "이어진 공백")
        lines.append(Line(number, original, cleaned, fixes, card_title))
    return lines


def unique_glosses(glosses: Iterable[str]) -> list[str]:
    unique: dict[str, str] = {}
    for gloss in glosses:
        unique.setdefault(make_gloss_key(gloss), gloss)
    return list(unique.values())


def split_glosses(text: str) -> list[str]:
    parts = []
    depth, start = 0, 0
    for index, char in enumerate(text):
        if char in "(（":
            depth += 1
        elif char in ")）" and depth:
            depth -= 1
        elif char in ",，、" and not depth:
            parts.append(text[start:index].strip())
            start = index + 1
    parts.append(text[start:].strip())
    return unique_glosses(part for part in parts if part)


def word_line(text: str, inherited: dict[str, list[str]], *, vocabulary: bool = False) -> WordLine | str:
    if text.startswith("-") or (vocabulary and text.startswith("#")):
        return "단어 줄이 아니다"
    surface, *rest = text.split()
    if not rest:
        return "낱말이 하나뿐이다"
    if vocabulary and kana_only(surface):
        reading, meanings = surface, rest
    else:
        reading, *meanings = rest
        if not kana_only(reading):
            return "읽기가 없다"
    glosses = split_glosses(" ".join(meanings)) if meanings else inherited.get(surface, [])
    if glosses:
        inherited[surface] = glosses
    return WordLine(surface, reading, glosses)


def read_card(file: str, block: list[Line], seen: set[str], notes: Notes) -> None:
    title = block[0].text[2:].split()
    if not title or len(title[0]) != 1 or not is_kanji(title[0]):
        notes.reject(file, block, "제목의 첫 낱말이 한자 한 글자가 아니다")
        return
    char, *meaning = title
    if len(block) < 2 or not re.fullmatch(r"[0-9]{4}", block[1].text):
        notes.reject(file, block, "ID가 숫자 네 자리가 아니다")
        return
    if char in seen:
        notes.reject(file, block, "같은 한자의 카드가 이미 있다")
        return

    card = Card(file, char, block[1].text, " ".join(meaning) or None)
    seen.add(char)
    section = ""
    inherited: dict[str, dict[str, list[str]]] = defaultdict(dict)
    for index, line in enumerate(block[2:], 2):
        text = line.text
        if text.startswith("### "):
            section = text[4:]
            if section not in SECTIONS:
                notes.reject(file, block[index:], "모르는 섹션")
                break
        elif text.startswith("#"):
            notes.reject(file, [line], "모르는 제목")
        elif match := LINK.fullmatch(text):
            name = re.split(r"[|#]", match[1], maxsplit=1)[0].strip()
            card.links.append(Link(nfc(name), line.number))
        elif section in WORD_SECTIONS:
            word = word_line(text, inherited[section])
            if isinstance(word, str):
                notes.reject(file, [line], word)
            else:
                word.section, word.order = section, len(card.words) + 1
                word.file, word.line, word.raw = file, line.number, line.original
                card.words.append(word)
        elif section == "음":
            parts = ON_SEPARATOR.split(text)
            corrected = "・".join(parts)
            if corrected != text:
                line.text = corrected
                line.fixes.append("가운뎃점")
            if all(kana_only(part) for part in parts):
                card.readings.extend(("음", part, "") for part in parts)
            else:
                notes.reject(file, [line], "음이 가나가 아니다")
        elif section == "훈":
            parts = text.split()
            if len(parts) == 2 and kana_only(parts[1]):
                card.readings.append(("훈", parts[1], parts[0]))
            else:
                notes.reject(file, [line], "훈 줄은 표기와 읽기다")
        else:
            notes.reject(file, [line], "섹션 밖의 줄")
    card.source_hash = fingerprint("\n".join(line.text for line in block))
    card.readings = list(dict.fromkeys(card.readings))
    notes.cards.append(card)


def read_card_file(file: str, text: str, seen: set[str], notes: Notes) -> None:
    lines = clean_lines(text, card=True)
    block: list[Line] = []
    for line in lines:
        if line.text == "---":
            continue
        if line.card_title:
            if block:
                read_card(file, block, seen, notes)
            block = [line]
        elif block:
            block.append(line)
        else:
            notes.reject(file, [line], "카드 밖의 줄")
    if block:
        read_card(file, block, seen, notes)
    notes.record_fixes(file, lines)


def read_vocabulary(file: str, text: str, notes: Notes) -> Vocabulary:
    lines = clean_lines(text)
    inherited: dict[str, list[str]] = {}
    words = []
    for line in lines:
        if line.text == "---":
            continue
        word = word_line(line.text, inherited, vocabulary=True)
        if isinstance(word, str):
            notes.reject(file, [line], word)
        else:
            word.file, word.line, word.raw = file, line.number, line.original
            words.append(word)
    notes.record_fixes(file, lines)
    return Vocabulary(file, Path(file).stem, words)


# 표현 노트

# 빈자리를 나타내는 물결. 전각 물결, 반각 물결, 물결 연산자로 적어도 `〜`로 읽는다.
GAP = "〜"
GAP_VARIANTS = str.maketrans({"~": GAP, "～": GAP, "∼": GAP, "〰": GAP})
# 칸 이름. 띄어쓰기는 보지 않는다(`붙는꼴`도 `붙는 꼴`이다).
EXPRESSION_FIELDS = {"읽기": "읽기", "뜻": "뜻", "붙는꼴": "붙는 꼴", "예문": "예문", "비슷한것": "비슷한 것"}
FIELD_LINE = re.compile(r"^(?:[-*] +)?([^:：]*?) *[:：] *(.*)$")
EXAMPLE_SEPARATOR = re.compile(r" *[/／] *")


def gapped(text: str) -> str:
    """물결을 `〜` 하나로 맞춘다."""
    return text.translate(GAP_VARIANTS)


def without_gaps(text: str) -> str:
    return text.replace(GAP, "")


def is_expression_text(text: str) -> bool:
    """표현의 표기로 읽을 수 있는 글. 한자, 가나, `々`, `〜`이고 빈자리만은 아니다."""
    return bool(without_gaps(text)) and all(is_kana(char) or is_kanji(char) or char in "々" + GAP for char in text)


def written_with_kanji(surface: str) -> bool:
    """v3: 넣을 수 있는 표기인가. 표기에 한자가 하나 이상 있다. 명세 "v3 워크플로"의 "1. 읽기".

    표현은 빈자리 `〜`를 빼고 본다. 장음 부호 `ー`는 가나라서 한자로 세지 않는다.
    반복 부호 `々`도 한자로 세지 않는다. 앞 글자를 되풀이하는 표시이지 한자가 아니고, 바르게 적은 표기에는
    그 앞에 한자가 있다(時々, 〜次第々々). `々`만 있고 한자가 없는 표기는 한자 표기로 보지 않는다.
    음훈, 읽기, 뜻, 붙는 꼴, 예문은 보지 않는다. 표기만 본다.
    """
    return any(is_kanji(char) for char in without_gaps(gapped(surface)))


def exclude_kana_words(notes: Notes) -> list[Excluded]:
    """표기에 한자가 없는 단어와 표현을 읽은 것에서 뺀다. 뺀 것은 `notes.excluded`에 적고 돌려준다.

    한자 카드는 카드에 적은 단어를, 어휘와 표현 노트는 줄과 블록을 본다. 카드 자체(한자, 음, 훈)는 빼지 않는다.
    노트 파일은 그대로다. 넣기(`run_import`)와 화면의 읽어 보기(`note_format.read_as`)가 함께 쓴다.
    """
    found: list[Excluded] = []

    def keep(lines: list[WordLine]) -> list[WordLine]:
        kept = []
        for line in lines:
            if written_with_kanji(line.surface):
                kept.append(line)
            else:
                found.append({"file": line.file or "", "line": line.line, "surface": line.surface})
        return kept

    for card in notes.cards:
        card.words = keep(card.words)
    for note in (*notes.vocabulary, *notes.expressions):
        note.words = keep(note.words)
    notes.excluded.extend(found)
    return found


def has_hangul(text: str) -> bool:
    return any("\uac00" <= char <= "\ud7a3" or "\u3131" <= char <= "\u318e" for char in text)


def field_line(text: str) -> tuple[str, str] | None:
    """`칸: 값`의 줄이면 (칸, 값)이다. 칸 이름이 모르는 것이면 칸은 빈 글이다."""
    match = FIELD_LINE.match(text)
    if match is None:
        return None
    return EXPRESSION_FIELDS.get(match[1].replace(" ", ""), ""), match[2].strip()


def example_value(value: str) -> tuple[str, str] | str:
    """예문의 값을 (일본어, 한국어)로 나눈다. 나눌 수 없으면 까닭이다."""
    # 가르는 `/`는 앞에 한글이 없는 것 가운데 마지막 것이다. 일본어 문장 속의 `3/5`에서 가르지 않고,
    # 한국어 뜻 속의 `/`에서도 가르지 않는다. 뒤에 한글이 없으면 한국어가 없는 예문이다.
    sentence, korean = value, ""
    for match in reversed(list(EXAMPLE_SEPARATOR.finditer(value))):
        before, after = value[:match.start()], value[match.end():]
        if not has_hangul(before):
            if has_hangul(after) or not after:
                sentence, korean = before, after
            break
    if not sentence or has_hangul(sentence):
        return "예문의 일본어와 한국어를 ` / `로 가른다"
    if not any(is_kana(char) or is_kanji(char) for char in sentence):
        return "예문에 일본어가 없다"
    if korean and not has_hangul(korean):
        return "예문의 ` / ` 뒤에 한국어가 없다"
    return sentence, korean


def similar_items(value: str) -> list[str]:
    return list(dict.fromkeys(
        gapped(part).replace(" ", "") for part in re.split(r"[,，、]", value) if part.strip()
    ))


def read_expression(file: str, block: list[Line], notes: Notes) -> WordLine | None:
    """블록 하나를 읽는다. 제목과 뜻이 없거나, 한자가 든 표현에 읽기가 없으면 블록 전체가 읽지 못한 부분이다."""
    def reject_block(reason: str) -> None:
        for line in block:
            line.fixes.clear()
        notes.reject(file, block, reason)

    title = block[0]
    written = title.text[2:].strip()
    surface = gapped(written)
    if surface != written:
        title.fixes.append("물결")
    if " " in surface:
        surface = surface.replace(" ", "")
        title.fixes.append("제목의 공백")
    if not is_expression_text(surface):
        reject_block("제목이 표현이 아니다. 한자, 가나, 〜로 적는다")
        return None
    expression = Expression(Spot(title.number, title.original, surface))
    rejected: list[tuple[Line, str]] = []
    for line in block[1:]:
        text = line.text
        parsed = field_line(text)
        if parsed is None:
            rejected.append((line, "칸 이름이 없다. `뜻: …`처럼 적는다"))
            continue
        name, value = parsed
        if not name:
            rejected.append((line, "모르는 칸"))
            continue
        if not value:
            continue
        spot = Spot(line.number, line.original, value)
        if name == "읽기":
            reading = without_gaps(gapped(value)).replace(" ", "")
            if expression.reading is not None:
                rejected.append((line, "읽기가 이미 있다"))
            elif not kana_only(reading):
                rejected.append((line, "읽기가 가나가 아니다"))
            else:
                spot.value = reading
                expression.reading = spot
        elif name == "뜻":
            expression.glosses.append(spot)
        elif name == "붙는 꼴":
            if expression.pattern is not None:
                rejected.append((line, "붙는 꼴이 이미 있다. 한 줄에 적는다"))
            else:
                expression.pattern = spot
        elif name == "예문":
            parts = example_value(value)
            if isinstance(parts, str):
                rejected.append((line, parts))
            else:
                expression.examples.append(ExampleLine(*parts, spot))
        else:
            expression.similar.extend(item for item in similar_items(value) if item not in expression.similar)

    glosses = split_glosses(", ".join(spot.value for spot in expression.glosses))
    has_kanji = any(is_kanji(char) or char == "々" for char in surface)
    reason = "뜻이 없다" if not glosses else "한자가 든 표현에 읽기가 없다" if has_kanji and expression.reading is None else None
    if reason == "한자가 든 표현에 읽기가 없다" and any(why == "읽기가 가나가 아니다" for _, why in rejected):
        reason = "읽기가 가나가 아니다"
    if reason is not None:
        reject_block(reason)
        return None
    for line, why in rejected:
        notes.reject(file, [line], why)
    reading = expression.reading.value if expression.reading is not None else without_gaps(surface)
    return WordLine(
        surface, reading, glosses, file=file, line=title.number, raw=title.original, expression=expression,
    )


def read_expressions(file: str, text: str, notes: Notes) -> Vocabulary:
    lines = clean_lines(text, card=True)
    words: list[WordLine] = []
    block: list[Line] = []

    def finish() -> None:
        if block:
            word = read_expression(file, block, notes)
            if word is not None:
                words.append(word)

    outside: list[Line] = []
    for line in lines:
        if line.text == "---":
            continue
        if line.card_title:
            finish()
            if outside:
                notes.reject(file, outside, outside_reason)
                outside = []
            block = [line]
        elif line.text.startswith("#") and not outside:
            # `###` 같은 다른 제목. 그 아래 칸이 앞 블록에 붙지 않게 블록을 끊고, 다음 `## `까지를 읽지 못한 부분으로 둔다.
            finish()
            block = []
            outside, outside_reason = [line], "모르는 제목. 표현은 `## `로 적는다"
        elif outside:
            outside.append(line)
        elif block:
            block.append(line)
        else:
            outside, outside_reason = [line], "표현 밖의 줄"
    finish()
    if outside:
        notes.reject(file, outside, outside_reason)
    notes.record_fixes(file, lines)
    return Vocabulary(file, Path(file).stem, words)


CARD, VOCABULARY, EXPRESSIONS = "카드", "어휘", "표현"
# v3 노트 넣기: 화면에서 넣은 노트를 두는 폴더. 노트 폴더 안이라 넣기마다 함께 읽고(단어가 사라진 것으로 잡히지 않는다)
# 고침의 줄도 찾는다. 점으로 시작해서 Mac의 `tools/yomori-sync`가 보지도 지우지도 않는다(`files_in`이 점 폴더를 건너뛴다).
# 아래에 형식마다 `카드/`, `어휘/`, `표현/`을 둔다. 폴더가 형식을 정하므로 이름은 숫자로 시작하지 않아도 된다.
UPLOADS = ".uploads"


def word_files(folder: Path) -> list[tuple[str, Path, str]]:
    """단어가 적힌 파일. (폴더에서 본 이름, 자리, 종류)의 목록이다. 종류는 카드, 어휘, 표현이다."""
    root = named_paths(folder)
    files = [
        (name, path, CARD) for name, path in root
        if name[0].isdigit() and name.endswith(".md") and path.is_file()
    ]
    for kind in (VOCABULARY, EXPRESSIONS):
        files.extend(
            (f"{kind}/{name}", path, kind) for name, path in named_paths(dict(root).get(kind, folder / kind))
            if name.endswith(".md") and path.is_file()
        )
    # 폴더의 카드가 먼저다. 같은 한자의 카드가 화면에서 넣은 노트에도 있으면 그쪽을 읽지 못한 부분으로 둔다.
    uploads = folder / UPLOADS
    for kind in (CARD, VOCABULARY, EXPRESSIONS):
        files.extend(
            (f"{UPLOADS}/{kind}/{name}", path, kind) for name, path in named_paths(uploads / kind)
            if name.endswith(".md") and not name.startswith(".") and path.is_file()
        )
    return files


def read_notes(folder: Path, texts: dict[str, str] | None = None) -> Notes:
    """노트 폴더를 읽는다. `texts`에 든 파일은 폴더의 것 대신 그 글로 읽는다.

    승인했지만 아직 노트에 적용하지 않은 고침을 적용한 것으로 치고 읽을 때 쓴다(`yomori/notefix.py`).
    """
    notes = Notes()
    texts = texts or {}
    paths = dict(named_paths(folder))
    seen: set[str] = set()
    for name, path, kind in word_files(folder):
        text = texts[name] if name in texts else read_text(path)
        if kind == CARD:
            read_card_file(name, text, seen, notes)
        elif kind == VOCABULARY:
            notes.vocabulary.append(read_vocabulary(name, text, notes))
        else:
            notes.expressions.append(read_expressions(name, text, notes))
    for name, path in named_paths(paths.get("notes", folder / "notes")):
        if name.endswith(".md") and path.is_file():
            original = read_text(path)
            notes.memos.append(MemoNote(Path(name).stem, original, fingerprint(original)))
    categories = paths.get("_분류.md")
    if categories is not None and categories.is_file():
        lines = clean_lines(read_text(categories))
        notes.categories = list(dict.fromkeys(line.text for line in lines))
        notes.record_fixes("_분류.md", lines)
    return notes

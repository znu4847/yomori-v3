"""문법 노트를 읽는다. `specs/note-format.md`의 "문법 노트".

`언어지식/문법/`의 파일 하나가 문법 노트 하나다. `## 제목`이 테마이고 그 아래 한 줄이 문형 하나다.
데이터베이스는 모른다. 저장은 `yomori/importer/grammar.py`가 한다.
"""
import re
from dataclasses import dataclass, field
from pathlib import Path

from yomori.importer.parse import clean_lines, fingerprint, named_paths, read_text

GRAMMAR_DIR = ("언어지식", "문법")
HEADING = re.compile(r"^(#{1,6}) +(.*)$")
TILDES = str.maketrans({"~": "〜", "～": "〜", "∼": "〜"})
# 줄을 고칠 때 쓴다. 앞의 공백, 문형, 사이의 공백, 뜻, 줄 끝의 공백
PARTS = re.compile(r"^(\s*)(\S+)(\s+)(.*?)(\s*)$", re.DOTALL)

BEFORE_THEME = "테마 제목 앞의 줄"
NO_MEANING = "뜻이 없는 줄"
OTHER_HEADING = "테마가 아닌 제목"
DUPLICATE = "같은 문형이 두 번 있다"


@dataclass
class GrammarLine:
    """문형 하나. `order`는 파일 안의 차례(1부터), `line`은 파일의 줄 번호, `raw`는 파일의 그 줄 그대로다."""
    theme: str
    order: int
    line: int
    raw: str
    pattern: str
    meaning: str


@dataclass
class StrayLine:
    """문형으로 읽지 못한 줄. 검사의 후보로 올린다."""
    line: int
    raw: str
    reason: str


@dataclass
class GrammarFile:
    file: str
    title: str
    source_hash: str
    lines: list[GrammarLine] = field(default_factory=list)
    stray: list[StrayLine] = field(default_factory=list)


def grammar_files(folder: Path) -> list[tuple[str, Path]]:
    """문법 노트의 파일. (폴더에서 본 이름, 자리)의 목록이다. 안의 폴더는 읽지 않는다."""
    where = folder
    for part in GRAMMAR_DIR:
        where = dict(named_paths(where)).get(part, where / part)
    prefix = "/".join(GRAMMAR_DIR)
    return [
        (f"{prefix}/{name}", path) for name, path in named_paths(where)
        if name.endswith(".md") and path.is_file()
    ]


def split_line(text: str) -> tuple[str, str] | None:
    """한 줄을 (문형, 뜻)으로 나눈다. 첫 공백 앞이 문형이다. 문형의 물결만 `〜`로 맞춘다."""
    pattern, _, meaning = text.strip().partition(" ")
    meaning = meaning.strip()
    if not pattern or not meaning:
        return None
    return pattern.translate(TILDES), meaning


def parse_grammar(file: str, text: str) -> GrammarFile:
    note = GrammarFile(file, Path(file).stem, fingerprint(text))
    theme: str | None = None
    seen: set[str] = set()
    for line in clean_lines(text):
        def stray(reason: str) -> None:
            note.stray.append(StrayLine(line.number, line.original, reason))

        heading = HEADING.match(line.text)
        if heading:
            if len(heading[1]) == 2:
                theme = heading[2].strip()
            else:
                stray(OTHER_HEADING)
            continue
        parts = split_line(line.text)
        if theme is None:
            stray(BEFORE_THEME)
        elif parts is None:
            stray(NO_MEANING)
        elif parts[0] in seen:
            stray(DUPLICATE)
        else:
            seen.add(parts[0])
            note.lines.append(GrammarLine(theme, len(note.lines) + 1, line.number, line.original, *parts))
    return note


def read_grammar(folder: Path, texts: dict[str, str] | None = None) -> list[GrammarFile]:
    """문법 노트를 읽는다. `texts`에 든 파일은 폴더의 것 대신 그 글로 읽는다(`read_notes`와 같다)."""
    texts = texts or {}
    return [
        parse_grammar(name, texts[name] if name in texts else read_text(path))
        for name, path in grammar_files(folder)
    ]


def edit_grammar_line(raw: str, field: str, value: str) -> str | None:
    """노트의 한 줄에서 문형이나 뜻만 바꾼 줄. 다른 쪽과 공백은 그대로 둔다. 못 고치면 `None`이다."""
    parts = PARTS.match(raw)
    if parts is None or not parts[4] or field not in ("문형", "뜻"):
        return None
    lead, pattern, gap, meaning, tail = parts.groups()
    if field == "문형":
        pattern = value
    else:
        meaning = value
    return f"{lead}{pattern}{gap}{meaning}{tail}"

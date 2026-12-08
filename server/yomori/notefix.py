"""승인한 고침을 데이터베이스에 넣고, 노트에 적용할 줄을 만든다.

흐름은 `specs/workflow.md`의 "고침"에 있다. 여기서 하는 일은 넷이다.

- 고칠 줄 만들기: 그 단어가 노트의 어느 줄에 적혀 있는지 찾아, 그 줄에서 고칠 칸만 바꾼 줄을 만든다.
  노트를 실제로 고치는 것은 Mac의 명령(`tools/yomori-sync`)이다. 서버는 옵시디언 폴더에 쓰지 않는다.
- 데이터베이스 고치기: 읽기, 뜻, 표기를 고친다. 고친 결과가 이미 있는 단어와 같아지면 하나로 합친다.
- 지문 맞추기: 고친 노트가 다시 들어와도 그 단어와 카드가 바뀐 것으로 보이지 않게 지문을 미리 새로 적는다.
- 아직 노트에 적용하지 않은 고침은, 넣을 때 적용한 것으로 치고 읽는다(`pending_texts`).
"""
import re
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any
from unicodedata import category, normalize

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from yomori.config import Settings
from yomori.db import utc_now
from yomori.importer.cards import (
    add_provisional, card_positions, guess_reading_types, link_missing_kanji, load_readings, reading_candidates,
)
from yomori.importer.example import EXAMPLES_PER_WORD
from yomori.importer.expressions import example_form, is_expression, lookup_surface
from yomori.importer.grammar import item_hash
from yomori.importer.grammar_parse import TILDES, edit_grammar_line, grammar_files, read_grammar, split_line
from yomori.importer.parse import (
    Notes, Spot, WordLine, clean_lines, example_value, field_line, gapped, is_expression_text, read_notes, read_text,
    split_glosses, without_gaps, word_files, word_line,
)
from yomori.importer.readings import hiragana, is_kana, is_kanji, kana_only
from yomori.importer.report import ImportReport
from yomori.importer.tasks import (
    ACTIVE_STATUSES, HOLDING_TASKS, check_words_input, close_finished_runs, example_text, kanji_meaning_row, number_words,
    prune_words, reading_type_row, word_input,
)
from yomori.importer.words import (
    ImportedWord, Source, check_word, collect_words, note_expression, note_reasons, raise_suspicions, word_hash,
)
from yomori.jmdict.lookup import lookup_with_connection, open_dictionary
from yomori.kanjidic.lookup import has_kanji_dictionary, lookup_kanji
from yomori.models import (
    Example, Fix, Intake, Kanji, MemoLink, QuizMiss, QuizTally, ReviewState, Task, Word, WordCategory, WordGloss, WordKanji, WordRelation, make_gloss_key,
)
from yomori.review import (
    EXAMPLE, NO_GLOSS, OPEN, VALUE_FIELDS, current_value, drop_open, example_values, fixes_of, same_spot, sync_review,
)

# 노트에 적용하기를 기다리는 상태. 적용하지 못한 것도 다음에 다시 해 본다.
WAITING = ("대기", "적용 못 함")
SAVED_SOURCE = "단어장"
TOKEN = re.compile(r"\S+")


class Invalid(ValueError):
    """받은 값이 맞지 않다. 400으로 답한다."""


class Unavailable(RuntimeError):
    """지금 할 수 없다. 409로 답한다."""


# 줄 고치기

def parse_line(raw: str, *, vocabulary: bool) -> WordLine | None:
    """줄 하나를 넣기와 같은 코드로 읽는다. 단어 줄이 아니면 None이다."""
    lines = clean_lines(raw)
    if len(lines) != 1:
        return None
    word = word_line(lines[0].text, {}, vocabulary=vocabulary)
    return word if isinstance(word, WordLine) else None


def edit_line(raw: str, field: str, value: str, *, vocabulary: bool) -> str | None:
    """단어 줄에서 한 칸만 바꾼 줄을 돌려준다. 다른 칸과 공백은 한 글자도 바꾸지 않는다.

    바꿀 수 없는 꼴이면 None이다. 가나만으로 된 어휘 노트의 단어는 읽기 칸이 없다.
    바꾼 줄은 넣기의 코드로 다시 읽어, 바꾸려던 칸만 바뀌었는지 확인한다.
    """
    before = parse_line(raw, vocabulary=vocabulary)
    spans = [match.span() for match in TOKEN.finditer(raw)]
    if before is None or not spans:
        return None
    has_reading = not (vocabulary and kana_only(before.surface) and before.surface == before.reading)
    first_gloss = 2 if has_reading else 1
    if field == "표기":
        start, end = spans[0]
        after = raw[:start] + value + raw[end:]
        wanted = (value, before.reading if has_reading else value, before.glosses)
    elif field == "읽기":
        if not has_reading or len(spans) < 2:
            return None
        start, end = spans[1]
        after = raw[:start] + value + raw[end:]
        wanted = (before.surface, value, before.glosses)
    elif field == "뜻":
        if len(spans) > first_gloss:
            after = raw[:spans[first_gloss][0]] + value + raw[spans[-1][1]:]
        else:
            after = raw[:spans[-1][1]] + " " + value + raw[spans[-1][1]:]
        wanted = (before.surface, before.reading, split_glosses(value))
    else:
        return None
    parsed = parse_line(after, vocabulary=vocabulary)
    if parsed is None or (parsed.surface, parsed.reading, parsed.glosses) != wanted:
        return None
    return after


# 블록의 칸 한 줄에서 값의 자리. 앞(목록 표시, 칸 이름, 쌍점과 공백), 값, 뒤의 공백이다.
FIELD_SPAN = re.compile(r"^(\s*(?:[-*] +)?[^:：]*?\s*[:：]\s*)(.*?)(\s*)$")
# 제목 앞의 보이지 않는 글자(BOM 등)는 넣기도 지우고 읽는다. 그대로 두고 값만 바꾼다.
TITLE_SPAN = re.compile(r"^([\s\ufeff\u200b\u200e\u200f\u2060]*##\s*)(.*?)(\s*)$")


def block_value(field: str, text: str) -> Any:
    """블록의 줄 하나를 넣기와 같은 코드로 읽은 값. 견줄 꼴로 돌려준다. 읽을 수 없으면 None이다."""
    lines = clean_lines(text, card=True)
    if len(lines) != 1:
        return None
    line = lines[0].text
    if field == "표기":
        return gapped(line[2:].strip()).replace(" ", "") if lines[0].card_title else None
    parsed = field_line(line)
    if parsed is None or parsed[0] != field:
        return None
    value = parsed[1]
    if field == "읽기":
        return without_gaps(gapped(value)).replace(" ", "")
    if field == "뜻":
        return split_glosses(value)
    if field == EXAMPLE:
        parts = example_value(value)
        return None if isinstance(parts, str) else parts
    return value


def edit_block_line(raw: str, field: str, value: str) -> str | None:
    """블록의 줄에서 값만 바꾼 줄을 돌려준다. 칸 이름, 쌍점, 공백은 한 글자도 바꾸지 않는다.

    바꾼 줄은 넣기의 코드로 다시 읽어, 그 칸이 고친 값으로 읽히는지 확인한다. 아니면 None이다.
    """
    match = (TITLE_SPAN if field == "표기" else FIELD_SPAN).match(raw)
    if match is None or block_value(field, raw) is None:
        return None
    after = match[1] + value + match[3]
    intended = {"뜻": split_glosses(value), EXAMPLE: example_value(value)}.get(field, value)
    return after if block_value(field, after) == intended else None


def block_spot(line: WordLine, field: str, current: str | None) -> Spot | None:
    """그 칸이 적힌 블록의 줄. 그 블록에 그 칸이 없으면 None이다."""
    expression = line.expression
    assert expression is not None
    if field == "표기":
        return expression.title
    if field == "읽기":
        return expression.reading
    if field == "뜻":
        if len(expression.glosses) > 1:
            raise Unavailable(f"뜻이 여러 줄에 적혀 있다({line.file} {line.line}줄의 블록). 옵시디언에서 고친다")
        return expression.glosses[0] if expression.glosses else None
    if field == "붙는 꼴":
        return expression.pattern
    return next((example.spot for example in expression.examples
                 if example_text(example.sentence, example.korean) == current), None)


def clean_value(field: str, value: Any, *, expression: bool = False) -> str:
    if not isinstance(value, str):
        raise Invalid("value는 글이다")
    value = "".join(char for char in value if category(char) not in {"Cc", "Cf"} or char in "\t\n\r")
    value = " ".join(value.split())
    if not value:
        raise Invalid("고칠 값이 비어 있다")
    if field == "읽기" and not kana_only(value):
        raise Invalid("읽기는 가나로만 적는다")
    if field == "표기" and expression:
        # 표현의 표기는 빈자리(`〜`)를 쓸 수 있다. 물결은 `〜`로 맞춘다.
        value = gapped(value).replace(" ", "")
        if not is_expression_text(value):
            raise Invalid("표현의 표기는 한자, 가나, 〜로 적는다")
    elif field == "표기" and not all(is_kana(char) or is_kanji(char) or char == "々" for char in value):
        raise Invalid("표기는 한자와 가나로 적는다")
    if field == EXAMPLE:
        parts = example_value(value)
        if isinstance(parts, str):
            raise Invalid(parts)
        value = example_text(*parts)
    if field == "뜻":
        # 나눈 뒤 다시 이은 꼴로 적는다. 화면에 보이는 값, 노트의 줄, 다시 의심하지 않으려고 견주는 값이 같아진다.
        value = ", ".join(split_glosses(value))
        if not value:
            raise Invalid("고칠 값이 비어 있다")
    return value


# 아직 노트에 적용하지 않은 고침

def waiting_fixes(session: Session) -> list[Fix]:
    return list(session.scalars(
        select(Fix).where(Fix.status == "고침", Fix.note_status.in_(WAITING)).order_by(Fix.decided_at, Fix.id)
    ))


def split_lines(text: str) -> list[str]:
    return text.replace("\r\n", "\n").split("\n")


def note_files(folder: Path) -> dict[str, Path]:
    """고침이 줄을 고칠 수 있는 파일. 단어가 적힌 노트와 문법 노트다. {폴더에서 본 이름: 자리}."""
    files = {name: path for name, path, _ in word_files(folder)}
    files.update(grammar_files(folder))
    return files


def judge(folder: Path, batches: list[list[dict[str, Any]]]) -> tuple[dict[str, str], list[str]]:
    """고침을 승인한 순서대로 노트에 맞춰 본다. (적용한 것으로 친 파일의 글, 고침마다의 판정)을 돌려준다.

    Mac의 명령과 같은 규칙이다. 고침 하나는 그 줄이 모두 글자까지 같을 때만 적용하고,
    하나라도 다르면 그 고침은 통째로 건너뛴다. 같은 글의 줄이 승인할 때와 다른 수만큼 있어도 건너뛴다.
    뒤의 고침은 앞의 고침이 적용된 줄을 본다. 같은 줄을 두 번 고쳤으면 뒤의 것의 `before`가 앞의 것의 `after`다.

    판정은 다섯이다. "대기"는 적용한 것으로 친 것, "일부"는 고칠 줄이 일부만 남은 것, "없는 파일"은 그 파일이
    폴더에 없는 것, "적용함"은 고칠 줄이 하나도 없고 고친 줄이 그 자리에 있는 것, "달라짐"은 둘 다 없는 것이다.
    """
    files = note_files(folder) if folder.is_dir() else {}
    lines: dict[str, list[str]] = {}
    changed: set[str] = set()
    states: list[str] = []
    for batch in batches:
        need = Counter((row["file"], row["before"]) for row in batch)
        for file, _ in need:
            if file in files and file not in lines:
                lines[file] = split_lines(read_text(files[file]))
        missing = {key for key in need if key[0] not in lines}
        if missing:
            # 그 파일이 폴더에서 잠시 빠졌다. 닫지 않고 기다린다. 있는 파일의 줄은 적용한 것으로 친다.
            states.append("없는 파일")
            need = Counter({key: count for key, count in need.items() if key not in missing})
            if any(lines[file].count(before) != count for (file, before), count in need.items()):
                continue
            after = {(row["file"], row["before"]): row["after"] for row in batch}
            for file in {file for file, _ in need}:
                lines[file] = [after.get((file, line), line) for line in lines[file]]
                changed.add(file)
            continue
        found = {key: lines[key[0]].count(key[1]) for key in need}
        if all(found[key] == count for key, count in need.items()):
            after = {(row["file"], row["before"]): row["after"] for row in batch}
            for file in {file for file, _ in need}:
                lines[file] = [after.get((file, line), line) for line in lines[file]]
                changed.add(file)
            states.append("대기")
        elif any(found.values()):
            states.append("일부")
        else:
            done = Counter((row["file"], row["after"]) for row in batch)
            here = all(lines[file].count(after) >= count for (file, after), count in done.items())
            states.append("적용함" if here else "달라짐")
    # 고친 줄이 그 자리에 없어도, 뒤의 고침이 그 줄을 다시 고쳐 적용된 것이면 이것도 적용된 것이다.
    for index in range(len(batches) - 1, -1, -1):
        if states[index] != "달라짐":
            continue
        later = {
            (row["file"], row["before"]) for other in range(index + 1, len(batches)) if states[other] == "적용함"
            for row in batches[other]
        }
        done = Counter((row["file"], row["after"]) for row in batches[index])
        if all(lines[file].count(after) >= count or (file, after) in later for (file, after), count in done.items()):
            states[index] = "적용함"
    return {file: "\n".join(lines[file]) for file in changed}, states


def virtual_texts(folder: Path, batches: list[list[dict[str, Any]]]) -> dict[str, str]:
    """고침을 승인한 순서대로 적용한 것으로 친 파일의 글. 손댄 파일만 돌려준다."""
    return judge(folder, batches)[0]


def pending_texts(session: Session, folder: Path) -> dict[str, str]:
    """넣을 때 쓴다. 승인했지만 아직 노트에 없는 고침을 적용한 것으로 치고 읽게 한다.

    그래야 고친 줄의 옛 값이 새 단어로 다시 생기지 않는다. 노트에 적용된 뒤에는 고칠 줄이 없어 아무 일도 없다.

    더 기다릴 까닭이 없는 고침은 이때 닫는다. 고칠 줄이 노트에 하나도 남아 있지 않은 고침이다.
    고친 줄이 그 자리에 있으면 이미 적용된 것이고(Mac의 명령이 고친 뒤 알리지 못했거나 내가 손으로 고쳤다),
    없으면 내가 그 줄을 다르게 고친 것이다. 고칠 줄이 일부만 남아 있거나 그 파일이 폴더에 없으면 그대로 둔다.
    """
    fixes = [fix for fix in waiting_fixes(session) if fix.note_lines]
    if not fixes:
        return {}
    texts, states = judge(folder, [fix.note_lines for fix in fixes])
    for fix, state in zip(fixes, states):
        if state == "적용함":
            fix.note_status, fix.note_reason, fix.applied_at = "적용함", "노트의 줄이 이미 고쳐져 있었다", fix.applied_at or utc_now()
        elif state == "달라짐":
            fix.note_status, fix.note_reason = "해당 없음", "노트의 줄이 승인할 때와 달라 적용하지 않는다"
    session.flush()
    return texts


def occurrences(notes: Notes, key: tuple[str, str]) -> list[WordLine]:
    lines = [line for card in notes.cards for line in card.words]
    lines.extend(line for note in [*notes.vocabulary, *notes.expressions] for line in note.words)
    return [line for line in lines if (line.surface, line.reading) == key]


def plan_block(line: WordLine, field: str, value: str, current: str | None) -> dict[str, Any] | None:
    """블록에서 그 칸의 줄 하나를 고칠 줄. 그 블록에 그 칸의 줄이 없으면 None이다."""
    spot = block_spot(line, field, current)
    if spot is None:
        return None
    after = edit_block_line(spot.raw, field, value)
    if after is None:
        raise Unavailable(f"노트의 줄을 고칠 수 없는 꼴이다({line.file} {spot.line}줄). 옵시디언에서 고친다")
    return {"file": line.file, "line": spot.line, "before": spot.raw, "after": after}


def check_lines(folder: Path, texts: dict[str, str], rows: list[dict[str, Any]]) -> None:
    """같은 글의 줄이 승인할 때와 같은 수만큼 있어야 한다. 다른 곳(다른 단어 줄, 훈 줄 등)에도 있으면 가릴 수 없다."""
    files = note_files(folder)
    for (file, before), count in Counter((row["file"], row["before"]) for row in rows).items():
        text = texts[file] if file in texts else read_text(files[file])
        if split_lines(text).count(before) != count:
            raise Unavailable(f"같은 글의 줄이 다른 곳에도 있어 가릴 수 없다({file}: {before.strip()}). 옵시디언에서 고친다")


def plan_lines(
    folder: Path, texts: dict[str, str], lines: list[WordLine], field: str, value: str, new_key: tuple[str, str],
) -> list[dict[str, Any]]:
    """그 단어가 적힌 줄마다 고칠 줄을 만든다. 고칠 수 없으면 `Unavailable`이다.

    뜻은 그 단어가 적힌 모든 줄에 같은 값으로 들어간다. 뜻을 적지 않고 윗줄에서 물려받던 줄에는 뜻을 적어 넣는다.
    """
    rows = []
    for line in lines:
        if line.expression is not None:
            row = plan_block(line, field, value, None)
            if row is None:
                raise Unavailable(f"블록에 {field} 줄이 없다({line.file} {line.line}줄의 블록). 옵시디언에서 고친다")
            if row["after"] != row["before"]:
                rows.append(row)
            continue
        where = f"{line.file} {line.line}줄"
        vocabulary = line.file.startswith("어휘/")
        after = edit_line(line.raw, field, value, vocabulary=vocabulary)
        parsed = parse_line(after, vocabulary=vocabulary) if after is not None else None
        # 고친 줄은 고친 뒤의 단어로 읽혀야 한다. 읽기 칸이 없는 줄(가나만으로 된 어휘 노트의 단어)이 섞이면 어긋난다.
        if parsed is None or (parsed.surface, parsed.reading) != new_key:
            raise Unavailable(f"노트의 줄을 고칠 수 없는 꼴이다({where}). 옵시디언에서 고친다")
        if after != line.raw:
            rows.append({"file": line.file, "line": line.line, "before": line.raw, "after": after})
    check_lines(folder, texts, rows)
    return rows


# 데이터베이스 고치기

def word_glosses(session: Session, word: Word) -> list[WordGloss]:
    return list(session.scalars(
        select(WordGloss).where(WordGloss.word_id == word.id).order_by(WordGloss.position, WordGloss.id)
    ))


def set_glosses(session: Session, word: Word, glosses: list[str], *, edited: bool) -> None:
    for line in word_glosses(session, word):
        session.delete(line)
    session.flush()
    session.add_all(
        WordGloss(word=word, position=position, gloss=gloss, written_by="옮겨 적음", edited=edited)
        for position, gloss in enumerate(glosses, 1)
    )
    session.flush()


def has_active_task(session: Session, word_id: int) -> bool:
    targets = session.scalars(select(Task.target).where(*HOLDING_TASKS))
    return any(word_id in (target or {}).get("word", []) for target in targets)


def drop_from_queue(session: Session, word: Word, kinds: tuple[str, ...]) -> None:
    """대기 중인 작업에서 이 단어를 뺀다. 옛 값으로 묻는 일이 남지 않게 하려는 것이다. 받아 간 작업은 둔다."""
    released: set[int] = set()
    # 화면 입력이 올린 작업은 건드리지 않는다. 지우면 그 단어의 단계가 넘어가지 못한다.
    for task in session.scalars(select(Task).where(
        Task.status == "대기", Task.kind.in_(kinds), Task.origin == "넣기",
    ).order_by(Task.id)):
        ids = (task.target or {}).get("word", [])
        if word.id not in ids:
            continue
        if task.kind == "merge_glosses" or not prune_words(task, {word.id}):
            session.delete(task)
            released.update(ids)
        else:
            released.add(word.id)
    if not released:
        return
    session.flush()
    for other in session.scalars(select(Word).where(Word.id.in_(released), Word.agent_done.is_(False))):
        holding = session.scalar(select(Intake.id).where(Intake.word_id == other.id, Intake.status != "끝남").limit(1))
        if holding is None and not has_active_task(session, other.id):
            other.agent_done = True
    close_finished_runs(session)


def queue(session: Session, kind: str, payload: Any, target: dict[str, list]) -> None:
    session.add(Task(kind=kind, input=payload, target=target, status="대기", origin="넣기"))


@dataclass
class Dictionaries:
    """사전 파일이 있을 때만 쓴다. 없으면 품사와 임시 한자의 후보를 채우지 않는다."""
    path: Path

    def available(self) -> bool:
        return self.path.is_file()

    def candidates(self, surface: str) -> list:
        if not self.available():
            return []
        with open_dictionary(self.path) as connection:
            # 표현은 빈자리(`〜`)를 빼고 찾는다. 넣기와 같다.
            return lookup_with_connection(lookup_surface(surface), connection)

    def kanji(self, chars: list[str]) -> dict:
        if not chars or not self.available():
            return {}
        with open_dictionary(self.path) as connection:
            return lookup_kanji(chars, connection) if has_kanji_dictionary(connection) else {}


def relink(session: Session, word: Word, positions: dict, dictionaries: Dictionaries, *, rebuild: bool) -> None:
    """고친 표기와 읽기에 한자 연결을 맞춘다. 넣기의 코드(`importer/cards.py`)를 그대로 쓴다.

    표기를 고쳤으면 연결을 새로 만든다. 읽기만 고쳤으면 카드가 정하지 않은 연결의 읽기 종류를 다시 정해 본다.
    코드가 정하지 못한 것이 남으면 `reading_type` 작업을, 뜻이 빈 임시 한자가 생겼으면 `kanji_meaning` 작업을 올린다.
    """
    chars = list(dict.fromkeys(char for char in word.surface if is_kanji(char)))
    drop_from_queue(session, word, ("reading_type",))
    if rebuild:
        for link in session.scalars(select(WordKanji).where(WordKanji.word_id == word.id)):
            session.delete(link)
        session.flush()
    if not chars:
        return
    kanji = {row.char: row for row in session.scalars(select(Kanji).where(Kanji.char.in_(chars)))}
    item = ImportedWord(word, {}, [], [], None)
    add_provisional(session, kanji, [item], ImportReport())
    session.flush()
    provisional = [char for char in chars if kanji[char].status == "임시"]
    dictionary = dictionaries.kanji(provisional)
    readings = load_readings(session)
    candidates = reading_candidates(kanji, readings, dictionary)
    link_missing_kanji(session, [item], kanji, candidates, positions)
    session.flush()

    inferred = guess_reading_types(word.surface, word.reading, candidates)
    key = word.surface, word.reading
    links = list(session.scalars(select(WordKanji).where(WordKanji.word_id == word.id).order_by(WordKanji.position)))
    for link in links:
        if link.edited:
            continue
        entry = positions.get(link.kanji.char, {}).get(key)
        if entry is not None:
            link.reading_type, link.card_order = entry
        elif link.card_order is None and link.position - 1 in inferred:
            link.reading_type = inferred[link.position - 1]
    session.flush()

    asked = any(
        task.kind == "reading_type" and word.id in (task.target or {}).get("word", [])
        for task in session.scalars(select(Task).where(Task.status.in_(ACTIVE_STATUSES)))
    )
    # 화면 입력의 한자 연결 단계가 이미 묻고 있으면 다시 묻지 않는다.
    if not asked and any(link.reading_type == "모름" and not link.edited for link in links):
        queue(session, "reading_type", {"words": number_words([reading_type_row(word, readings)])}, {"word": [word.id]})
        word.agent_done = False
    empty = [char for char in provisional if not kanji[char].meaning and not kanji[char].edited]
    if empty:
        for target in session.scalars(select(Task.target).where(
            Task.kind == "kanji_meaning", Task.status.in_(ACTIVE_STATUSES),
        )):
            empty = [char for char in empty if char not in (target or {}).get("kanji", [])]
    if empty:
        example = [{**word_input(word), "glosses": [line.gloss for line in word_glosses(session, word)]}]
        rows = [kanji_meaning_row(char, dictionary, example) for char in empty]
        queue(session, "kanji_meaning", {"kanji": rows}, {"kanji": empty})


def recheck(session: Session, word: Word, sources: dict[str, Source] | None, dictionaries: Dictionaries) -> ImportedWord:
    """표기나 읽기를 고친 단어에 코드의 검사를 다시 한다. 넣기의 검사와 같은 코드다.

    옛 값에 붙어 있던 코드의 열린 후보(카드의 한자가 표기에 없다, 사전의 읽기)는 지우고 지금 값으로 다시 올린다.
    내가 고쳐 넣은 값, 맞다고 한 값은 다시 올라가지 않는다. 에이전트의 후보는 건드리지 않는다.
    """
    for field in ("그 밖", "읽기"):
        drop_open(session, word, found_by="코드", field=field)
    glosses = [line.gloss for line in word_glosses(session, word)]
    candidates = dictionaries.candidates(word.surface)
    match = next((c for c in candidates if hiragana(c.reading) == hiragana(word.reading)), None)
    pos = word.pos
    found = check_word(word, note_reasons(word.surface, sources) if sources else [], glosses, candidates, match)
    if match is None:
        # 사전에 없는 단어의 품사(웹에서 확인해 적은 것)는 지우지 않는다.
        word.pos = pos
    raise_suspicions(session, word, [item for item in found if item[1] != NO_GLOSS], glosses)
    return ImportedWord(word, sources or {}, glosses, candidates, match)


def refresh_checks(session: Session, item: ImportedWord) -> None:
    """대기 중인 `check_words`에 든 이 단어의 줄을 지금 값으로 바꾼다. 옛 값으로 묻지 않게 하려는 것이다."""
    word = item.word
    for task in session.scalars(select(Task).where(Task.status == "대기", Task.kind == "check_words")):
        ids = (task.target or {}).get("word", [])
        if word.id not in ids:
            continue
        fresh = check_words_input([item])[0]
        seen: set[int] = set()
        kept = []
        for word_id, row in zip(ids, task.input["words"]):
            # 합쳐진 단어는 한 작업에 두 번 들 수 있다. 한 번만 묻는다.
            if word_id not in seen:
                seen.add(word_id)
                kept.append((word_id, {**row, **fresh} if word_id == word.id else row))
        task.target = {**task.target, "word": [word_id for word_id, _ in kept]}
        task.input = {**task.input, "words": number_words([
            {key: value for key, value in row.items() if key != "ref"} for _, row in kept
        ])}


def merge_words(session: Session, source: Word, target: Word) -> None:
    """`source`를 `target`으로 합친다. 뜻, 한자 연결, 카테고리, 관계, 메모 연결, 후보, 작업을 옮기고 `source`를 지운다.

    잃는 것이 없게 한다. 같은 것이 양쪽에 있으면 `target`의 것을 두고, 한쪽에만 있는 것은 옮긴다.
    """
    kept = word_glosses(session, target)
    keys = {line.gloss_key for line in kept}
    position = max((line.position for line in kept), default=0)
    for line in word_glosses(session, source):
        if make_gloss_key(line.gloss) not in keys:
            position += 1
            keys.add(make_gloss_key(line.gloss))
            session.add(WordGloss(
                word=target, position=position, gloss=line.gloss, written_by=line.written_by, edited=line.edited,
            ))

    if source.surface == target.surface:
        links = {link.position: link for link in session.scalars(select(WordKanji).where(WordKanji.word_id == target.id))}
        for link in list(session.scalars(select(WordKanji).where(WordKanji.word_id == source.id))):
            mine = links.get(link.position)
            if mine is None:
                link.word = target
            elif not mine.edited:
                if mine.card_order is None and link.card_order is not None:
                    mine.reading_type, mine.card_order = link.reading_type, link.card_order
                elif mine.reading_type == "모름":
                    mine.reading_type = link.reading_type

    categories = {link.category_id: link for link in session.scalars(
        select(WordCategory).where(WordCategory.word_id == target.id)
    )}
    for link in list(session.scalars(select(WordCategory).where(WordCategory.word_id == source.id))):
        mine = categories.get(link.category_id)
        if mine is None:
            link.word = target
        elif link.assigned_by == "나" and mine.assigned_by != "나" and not mine.edited:
            mine.assigned_by = "나"

    def pair(a: int, b: int) -> tuple[int, int]:
        return (a, b) if a < b else (b, a)

    relations = {
        (*pair(row.word_a_id, row.word_b_id), row.kind): row for row in session.scalars(
            select(WordRelation).where(or_(WordRelation.word_a_id == target.id, WordRelation.word_b_id == target.id))
        )
    }
    for row in list(session.scalars(
        select(WordRelation).where(or_(WordRelation.word_a_id == source.id, WordRelation.word_b_id == source.id))
    )):
        other = row.word_b_id if row.word_a_id == source.id else row.word_a_id
        if other != target.id:
            mine = relations.get((*pair(target.id, other), row.kind))
            if mine is None:
                a, b = pair(target.id, other)
                session.add(WordRelation(
                    word_a_id=a, word_b_id=b, kind=row.kind, note=row.note, created_by=row.created_by, edited=row.edited,
                ))
            elif not mine.note and row.note and not mine.edited:
                mine.note = row.note
        session.delete(row)

    # 예문은 단어마다 셋까지다(29). 표현 노트의 예문은 남는 단어에 노트의 예문이 없을 때 옮긴다. 내가 쓰거나 고친
    # 예문은 모두 옮긴다. 에이전트의 예문은 남는 단어의 것, 지워지는 단어의 것의 차례로 셋이 찰 때까지 두고 나머지는
    # 지운다(지워지는 단어의 것은 그 단어와 함께 지워진다). 옮긴 에이전트의 예문은 지문이 맞지 않아 다음 넣기에서 다시 쓴다.
    noted = select(Example).where(Example.note_order.is_not(None))
    if session.scalar(noted.where(Example.word_id == target.id).limit(1)) is None:
        for example in session.scalars(noted.where(Example.word_id == source.id)):
            example.word_id = target.id
    session.flush()
    own = select(Example).where(Example.note_order.is_(None)).order_by(Example.id)
    mine, theirs = (list(session.scalars(own.where(Example.word_id == word.id))) for word in (target, source))
    kept = lambda example: example.edited or example.written_by == "나"  # noqa: E731
    for example in theirs:
        if kept(example):
            example.word_id = target.id
    session.flush()
    standing = sum(1 for example in session.scalars(select(Example).where(Example.word_id == target.id))
                   if example.note_order is not None or kept(example))
    for example in [example for example in mine if not kept(example)] + [example for example in theirs if not kept(example)]:
        if standing < EXAMPLES_PER_WORD:
            example.word_id = target.id
            standing += 1
        elif example.word_id == target.id:
            session.delete(example)
    if target.pattern is None:
        target.pattern = source.pattern
    if source.similar:
        target.similar = list(dict.fromkeys([*(target.similar or []), *source.similar]))

    memo_links = {(link.memo_id, link.linked_by) for link in session.scalars(
        select(MemoLink).where(MemoLink.word_id == target.id)
    )}
    for link in list(session.scalars(select(MemoLink).where(MemoLink.word_id == source.id))):
        if (link.memo_id, link.linked_by) not in memo_links:
            link.word = target

    for intake in session.scalars(select(Intake).where(Intake.word_id == source.id)):
        intake.word = target
    for task in session.scalars(select(Task).where(Task.status.in_(ACTIVE_STATUSES))):
        ids = (task.target or {}).get("word", [])
        if source.id not in ids:
            continue
        rows = task.input.get("words") if isinstance(task.input, dict) else None
        batch = isinstance(rows, list) and len(rows) == len(ids)
        if task.status == "대기" and target.id in ids and batch and prune_words(task, {source.id}):
            # 두 단어가 같은 묶음에 들어 있었다. 한 단어를 두 번 묻지 않게 지워지는 쪽의 줄을 뺀다.
            continue
        task.target = {**task.target, "word": [target.id if word_id == source.id else word_id for word_id in ids]}
    for fix in fixes_of(session, source):
        fix.word = target
    for miss in session.scalars(select(QuizMiss).where(QuizMiss.word_id == source.id)):
        miss.word = target
    # 푼 수와 맞힌 수는 유형마다 더한다.
    kept_tally = {row.type: row for row in session.scalars(select(QuizTally).where(QuizTally.word_id == target.id))}
    for row in list(session.scalars(select(QuizTally).where(QuizTally.word_id == source.id))):
        if row.type in kept_tally:
            kept_tally[row.type].asked += row.asked
            kept_tally[row.type].right += row.right
            session.delete(row)
        else:
            row.word = target
    # 복습 상태는 단어마다 하나다. 기한이 먼저인 것(같으면 단계가 낮은 것)을 남긴다. 잊었을 수 있는 쪽에 맞춘다.
    states = list(session.scalars(select(ReviewState).where(ReviewState.word_id.in_((source.id, target.id)))))
    if states:
        kept = min(states, key=lambda state: (state.due, state.stage, state.word_id != target.id))
        for state in states:
            if state is not kept:
                session.delete(state)
        session.flush()
        kept.word = target
    if target.source_memo_id is None and target.source == "메모":
        target.source_memo_id = source.source_memo_id
    target.agent_done = target.agent_done and source.agent_done
    session.flush()
    session.delete(source)
    session.flush()


def queue_merge(session: Session, word: Word, sources: dict[str, Source]) -> None:
    """합친 단어의 뜻이 적힌 곳마다 다르면 넣기와 같이 `merge_glosses`를 올린다."""
    glosses = {source.name: source.glosses for source in sources.values() if source.glosses}
    if len({frozenset(map(make_gloss_key, values)) for values in glosses.values()}) < 2:
        return
    written = {make_gloss_key(gloss) for values in glosses.values() for gloss in values}
    extra = [line.gloss for line in word_glosses(session, word) if line.gloss_key not in written and not line.edited]
    rows = [{"card": name, "glosses": values} for name, values in glosses.items()]
    if extra:
        # 맞추기는 입력에 없는 표현이 단어에 있으면 넣지 않는다. 노트에 없는 뜻(에이전트가 쓴 것)도 함께 싣는다.
        rows.append({"card": SAVED_SOURCE, "glosses": extra})
    drop_from_queue(session, word, ("merge_glosses",))
    queue(session, "merge_glosses", {"word": word_input(word), "sources": rows}, {"word": [word.id]})
    word.agent_done = False


def close(fix: Fix, value: str, now: datetime, note_status: str, reason: str | None = None) -> None:
    fix.status, fix.fixed, fix.decided_at = "고침", value, now
    fix.note_status, fix.note_reason = note_status, reason
    if note_status == "적용함":
        fix.applied_at = now


def apply_kanji(session: Session, fix: Fix, value: str, now: datetime) -> dict[str, Any]:
    kanji = fix.kanji
    if value == (kanji.meaning or ""):
        raise Invalid("지금 값과 같다. 맞으면 맞음을 누른다")
    # 한자의 뜻은 카드의 제목이다. 노트에는 적용하지 않으므로 다시 넣을 때 덮이지 않게 `edited`를 켠다.
    kanji.meaning, kanji.edited = value, True
    for other in fixes_of(session, kanji, only_open=True):
        if other.field == fix.field:
            close(other, value, now, "해당 없음", "한자의 뜻은 노트에 적용하지 않는다")
    sync_review(session, kanji)
    return {"id": fix.id, "status": fix.status, "kind": "kanji", "char": kanji.char, "merged": False,
            "note_status": fix.note_status, "note_reason": fix.note_reason, "needs_review": kanji.needs_review}


def apply_fix(session: Session, fix: Fix, value: Any, settings: Settings, now: datetime) -> dict[str, Any]:
    """"고침". 데이터베이스를 바로 고치고, 같은 고침을 노트에 적용할 목록에 올린다."""
    if fix.status != OPEN:
        raise Unavailable(f"이미 닫힌 후보다({fix.status})")
    if fix.field not in VALUE_FIELDS:
        raise Unavailable("값을 고칠 수 없는 후보다. 노트를 직접 고치거나 맞음으로 닫는다")
    if fix.grammar_note is not None:
        raise Unavailable("값을 고칠 수 없는 후보다. 노트를 직접 고치거나 맞음으로 닫는다")
    if fix.grammar_item is not None:
        value = clean_grammar_value(fix.field, value)
    else:
        value = clean_value(fix.field, value, expression=fix.word is not None and is_expression(fix.word))
    # 넣기의 코드는 조회하기 전에 고친 것을 저절로 내보내는 세션을 전제로 한다.
    autoflush, session.autoflush = session.autoflush, True
    try:
        if fix.grammar_item is not None:
            return apply_grammar(session, fix, value, settings, now)
        if fix.kanji is not None:
            return apply_kanji(session, fix, value, now)
        if fix.field in BLOCK_FIELDS:
            return apply_block_field(session, fix, value, settings, now)
        return apply_word(session, fix, value, settings, now)
    finally:
        session.autoflush = autoflush


def source_glosses(groups: dict, skip: set[tuple[str, str]]) -> dict:
    return {
        key: [(source.name, source.glosses) for source in sources.values()]
        for key, sources in groups.items() if key not in skip
    }


def apply_word(session: Session, fix: Fix, value: str, settings: Settings, now: datetime) -> dict[str, Any]:
    word = fix.word
    field = fix.field
    old_key = word.surface, word.reading
    if field == "뜻":
        if split_glosses(value) == [line.gloss for line in word_glosses(session, word)]:
            raise Invalid("지금 값과 같다. 맞으면 맞음을 누른다")
        new_key = old_key
    else:
        if value == current_value(session, word, field):
            raise Invalid("지금 값과 같다. 맞으면 맞음을 누른다")
        if field == "읽기":
            new_key = word.surface, value
        elif is_expression(word) and kana_only(without_gaps(word.surface)) and without_gaps(word.surface) == word.reading:
            # 가나만으로 된 표현은 읽기 줄을 적지 않으면 표기에서 빈자리를 뺀 것이 읽기다. 읽기 줄이 있으면 아래에서 맞춘다.
            new_key = value, without_gaps(value)
        elif kana_only(word.surface) and word.surface == word.reading:
            # 가나만으로 된 단어는 표기가 곧 읽기다. 어휘 노트의 줄에는 읽기 칸이 따로 없다.
            new_key = value, value
        else:
            new_key = value, word.reading

    # 1. 노트의 줄. 앞서 승인한 고침은 이미 적용된 것으로 치고 읽는다.
    folder = settings.notes_dir
    waiting = [row.note_lines for row in waiting_fixes(session) if row.note_lines]
    texts = virtual_texts(folder, waiting) if folder.is_dir() else {}
    before = read_notes(folder, texts) if folder.is_dir() else None
    lines = occurrences(before, old_key) if before is not None else []
    # 노트에서 온 단어인데 서버에 노트 폴더가 없으면 어느 줄을 고칠지 알 수 없다. 데이터베이스만 고치지 않는다.
    # 폴더는 있는데 그 단어의 줄이 없으면(노트에서 사라진 단어) 노트에 적용할 것이 없다.
    if before is None and word.source_hash is not None:
        raise Unavailable("서버에 노트 폴더가 없어 고칠 줄을 찾을 수 없다. 노트를 보낸 뒤에 고친다")
    if field == "표기" and lines and new_key != (value, word.reading) and all(line.expression for line in lines):
        written = {line.expression.reading is not None for line in lines}
        if written == {True}:
            new_key = value, word.reading
    rows = plan_lines(folder, texts, lines, field, value, new_key) if lines else []
    after = read_notes(folder, virtual_texts(folder, [*waiting, rows])) if rows else before
    # 블록은 줄마다 다시 읽어 볼 수 없는 것(제목의 표기로 정해지는 읽기)이 있다. 고친 노트에서 그 단어가 같은 수만큼 읽혀야 한다.
    if rows and any(line.expression for line in lines) and len(occurrences(after, new_key)) != len(lines):
        raise Unavailable(
            "고친 값의 표현이 노트에 이미 있거나, 고친 블록이 고친 값으로 읽히지 않는다. 옵시디언에서 고친다"
        )

    groups_before = collect_words(before) if lines else {}
    groups_after = collect_words(after) if lines else {}
    # 고친 줄에서 뜻을 물려받는 줄이 있으면 승인하지 않은 다른 단어의 뜻이 따라 바뀌거나 사라진다. 물린다.
    skip = {old_key, new_key}
    was, now_is = source_glosses(groups_before, skip), source_glosses(groups_after, skip)
    if was != now_is:
        other_key = next(key for key in [*was, *now_is] if was.get(key) != now_is.get(key))
        raise Unavailable(
            f"이 줄의 뜻을 물려받는 줄이 있어({' '.join(other_key)}) 앱에서 고치면 그 단어의 뜻도 바뀐다. 옵시디언에서 고친다"
        )
    synced = bool(lines) and word.source_hash == word_hash(old_key[0], groups_before[old_key])

    # 2. 데이터베이스
    dictionaries = Dictionaries(settings.dictionary_path)
    positions = card_positions(after.cards) if lines else {}
    other = None
    if field == "뜻":
        drop_from_queue(session, word, ("merge_glosses",))
        set_glosses(session, word, split_glosses(value), edited=not lines)
    else:
        other = session.scalar(select(Word).where(Word.surface == new_key[0], Word.reading == new_key[1]))
        if other is None:
            word.surface, word.reading = new_key
            session.flush()
            relink(session, word, positions, dictionaries, rebuild=field == "표기")
        else:
            if new_key in groups_before:
                synced = synced and other.source_hash == word_hash(new_key[0], groups_before[new_key])
            if other.source == "어휘 노트" and word.source == "책":
                other.source = "책"
            merge_words(session, word, other)
            word = other
            relink(session, word, positions, dictionaries, rebuild=False)

    # 3. 후보를 닫는다. 같은 칸을 의심한 다른 열린 후보도 함께 닫힌다.
    if not lines:
        close(fix, value, now, "해당 없음", "노트에 없는 단어다")
    elif rows:
        fix.note_lines = rows
        close(fix, value, now, "대기")
    else:
        close(fix, value, now, "적용함", "노트의 줄이 이미 같은 값이다")
    for sibling in fixes_of(session, word, only_open=True):
        if sibling.field == field:
            close(sibling, value, now, "해당 없음", "같은 칸의 다른 후보와 함께 고쳤다")
    session.flush()

    # 4. 표기나 읽기를 고쳤으면 코드의 검사를 지금 값으로 다시 한다. 대기 중인 에이전트의 검사도 지금 값으로 묻게 한다.
    sources = groups_after.get(new_key)
    if field == "뜻":
        glosses = [line.gloss for line in word_glosses(session, word)]
        candidates = dictionaries.candidates(word.surface)
        match = next((c for c in candidates if hiragana(c.reading) == hiragana(word.reading)), None)
        item = ImportedWord(word, sources or {}, glosses, candidates, match)
    else:
        item = recheck(session, word, sources, dictionaries)
    refresh_checks(session, item)
    sync_review(session, word)

    # 5. 지문. 고친 노트가 다시 들어와도 이 단어와 카드가 바뀐 것으로 보이지 않게 한다.
    #    고치기 전에 이미 노트와 어긋나 있던 단어는 비워 두어, 다음 넣기가 바뀐 단어로 다루게 한다.
    if lines:
        word.source_hash = word_hash(new_key[0], sources) if synced and sources else None
        hashes = {card.char: card.source_hash for card in before.cards}
        changed = {card.char: card for card in after.cards if hashes.get(card.char) != card.source_hash}
        if changed:
            for kanji in session.scalars(select(Kanji).where(Kanji.char.in_(changed))):
                if kanji.source_hash == hashes.get(kanji.char):
                    kanji.source_hash = changed[kanji.char].source_hash
        if other is not None and sources:
            queue_merge(session, word, sources)
    session.flush()
    return {"id": fix.id, "status": fix.status, "kind": "word", "word_id": word.id, "merged": other is not None,
            "note_status": fix.note_status, "note_reason": fix.note_reason, "needs_review": word.needs_review}


# 블록에만 있는 칸(붙는 꼴, 예문)

BLOCK_FIELDS = ("붙는 꼴", EXAMPLE)


def apply_block_field(session: Session, fix: Fix, value: str, settings: Settings, now: datetime) -> dict[str, Any]:
    """표현의 붙는 꼴이나 예문 하나를 고친다. 표기와 읽기가 그대로여서 단어가 바뀌거나 합쳐지지 않는다.

    노트의 줄은 그 칸이 적힌 블록의 줄만 고친다. 예문은 그때의 값(`fix.current`)과 같은 예문의 줄이다.
    고친 노트를 다시 읽어 이 단어의 그 칸만 바뀌었는지, 다른 단어가 하나도 바뀌지 않았는지 확인한다.
    """
    word = fix.word
    field = fix.field
    key = word.surface, word.reading
    current = fix.current if field == EXAMPLE else (word.pattern or "")
    if value == current:
        raise Invalid("지금 값과 같다. 맞으면 맞음을 누른다")
    if field == EXAMPLE and current not in example_values(session, word):
        raise Unavailable("이 예문이 지금 단어장에 없다. 노트에서 바뀌었다")

    folder = settings.notes_dir
    waiting = [row.note_lines for row in waiting_fixes(session) if row.note_lines]
    texts = virtual_texts(folder, waiting) if folder.is_dir() else {}
    before = read_notes(folder, texts) if folder.is_dir() else None
    if before is None and word.source_hash is not None:
        raise Unavailable("서버에 노트 폴더가 없어 고칠 줄을 찾을 수 없다. 노트를 보낸 뒤에 고친다")
    lines = [line for line in occurrences(before, key) if line.expression is not None] if before is not None else []
    rows = [row for line in lines if (row := plan_block(line, field, value, current)) is not None]
    if lines and not rows:
        raise Unavailable(f"노트의 블록에 {field} 줄이 없다. 옵시디언에서 적는다")
    rows = [row for row in rows if row["after"] != row["before"]]
    if rows:
        check_lines(folder, texts, rows)
    after = read_notes(folder, virtual_texts(folder, [*waiting, rows])) if rows else before

    groups_before = collect_words(before) if lines else {}
    groups_after = collect_words(after) if lines else {}
    if lines:
        # 그 칸 말고는 아무것도 바뀌지 않아야 한다. 다른 단어의 지문이 하나라도 다르면 물린다.
        for other in {*groups_before, *groups_after} - {key}:
            if other not in groups_before or other not in groups_after or (
                word_hash(other[0], groups_before[other]) != word_hash(other[0], groups_after[other])
            ):
                raise Unavailable(f"고치면 다른 단어({' '.join(other)})도 바뀐다. 옵시디언에서 고친다")
        expression = note_expression(groups_after.get(key, {}))
        wanted = example_value(value) if field == EXAMPLE else value
        if expression is None or (wanted not in expression.examples if field == EXAMPLE else expression.pattern != value):
            raise Unavailable("고친 블록이 고친 값으로 읽히지 않는다. 옵시디언에서 고친다")
    synced = bool(lines) and word.source_hash == word_hash(key[0], groups_before[key])

    if field == "붙는 꼴":
        word.pattern = value
    else:
        sentence, korean = example_value(value)
        for row in session.scalars(select(Example).where(Example.word_id == word.id, Example.note_order.is_not(None))):
            if example_text(row.sentence, row.korean) == current:
                row.sentence, row.korean, row.form = sentence, korean, example_form(word.surface, sentence)
                # 노트에 없는 예문은 다시 넣을 때 덮이지 않게 한다.
                row.edited = row.edited or not lines
                break

    if not lines:
        close(fix, value, now, "해당 없음", "노트에 없는 단어다")
    elif rows:
        fix.note_lines = rows
        close(fix, value, now, "대기")
    else:
        close(fix, value, now, "적용함", "노트의 줄이 이미 같은 값이다")
    for sibling in fixes_of(session, word, only_open=True):
        if same_spot(fix, sibling):
            close(sibling, value, now, "해당 없음", "같은 칸의 다른 후보와 함께 고쳤다")
    session.flush()

    sources = groups_after.get(key)
    dictionaries = Dictionaries(settings.dictionary_path)
    glosses = [line.gloss for line in word_glosses(session, word)]
    candidates = dictionaries.candidates(word.surface)
    match = next((c for c in candidates if hiragana(c.reading) == hiragana(word.reading)), None)
    refresh_checks(session, ImportedWord(word, sources or {}, glosses, candidates, match))
    sync_review(session, word)
    if lines:
        word.source_hash = word_hash(key[0], sources) if synced and sources else None
    session.flush()
    return {"id": fix.id, "status": fix.status, "kind": "word", "word_id": word.id, "merged": False,
            "note_status": fix.note_status, "note_reason": fix.note_reason, "needs_review": word.needs_review}


# 문법 노트의 문형

def clean_grammar_value(field: str, value: Any) -> str:
    """문형은 물결을 `〜`로 맞추고 공백을 받지 않는다(첫 공백 앞이 문형이다). 뜻은 한 줄이다.

    넣기가 줄을 읽을 때 맞추는 것(합친 꼴, 전각 공백과 탭, 이어진 공백)을 여기서도 맞춘다.
    그러지 않으면 고친 노트를 다시 읽은 값이 넣은 값과 달라 문형이 새로 생긴다.
    """
    if not isinstance(value, str):
        raise Invalid("value는 글이다")
    value = normalize("NFC", value)
    value = "".join(char for char in value if category(char) not in {"Cc", "Cf"} or char in "\t\n\r").strip()
    if "\n" in value or "\r" in value:
        raise Invalid("문형은 한 줄로 적는다" if field == "문형" else "뜻은 한 줄로 적는다")
    value = " ".join(value.split())
    if not value:
        raise Invalid("고칠 값이 비어 있다")
    if field == "문형":
        value = value.translate(TILDES)
        if " " in value:
            raise Invalid("문형에는 공백을 적지 않는다")
    return value


def apply_grammar(session: Session, fix: Fix, value: str, settings: Settings, now: datetime) -> dict[str, Any]:
    """문형이나 그 뜻을 고친다. 노트에서는 그 문형이 적힌 한 줄의 그 칸만 바뀐다.

    문형은 노트마다 하나뿐이어서 합쳐지는 일이 없다. 같은 문형이 이미 있으면 받지 않는다.
    승인한 값이므로 다시 검사하지 않게 `checked_hash`를 고친 값으로 적는다.
    """
    item = fix.grammar_item
    note = item.note
    field = fix.field
    if value == (item.pattern if field == "문형" else item.meaning):
        raise Invalid("지금 값과 같다. 맞으면 맞음을 누른다")
    if field == "문형" and any(other.pattern == value for other in note.items if other is not item):
        raise Invalid("같은 문형이 이미 있다")

    folder = settings.notes_dir
    if not folder.is_dir():
        raise Unavailable("서버에 노트 폴더가 없어 고칠 줄을 찾을 수 없다. 노트를 보낸 뒤에 고친다")
    waiting = [row.note_lines for row in waiting_fixes(session) if row.note_lines]
    texts = virtual_texts(folder, waiting)
    parsed = next((file for file in read_grammar(folder, texts) if file.file == note.file), None)
    line = next((row for row in parsed.lines if row.pattern == item.pattern), None) if parsed is not None else None
    if line is None:
        raise Unavailable("노트에서 이 문형의 줄을 찾지 못했다. 노트를 보낸 뒤에 다시 한다")
    if field == "문형" and any(row.pattern == value for row in parsed.lines):
        raise Invalid("같은 문형이 이미 있다")
    wanted = (value, line.meaning) if field == "문형" else (line.pattern, value)
    after = edit_grammar_line(line.raw, field, value)
    # 고친 줄을 넣기가 읽는 대로 읽어 본다(전각 공백과 탭으로 가른 줄, 공백이 이어진 줄도 넣기는 읽는다).
    read = clean_lines(after) if after is not None else []
    if len(read) != 1 or split_line(read[0].text) != wanted:
        raise Unavailable(f"노트의 줄을 고칠 수 없는 꼴이다({note.file} {line.line}줄). 옵시디언에서 고친다")
    rows = [{"file": note.file, "line": line.line, "before": line.raw, "after": after}] if after != line.raw else []
    if rows:
        check_lines(folder, texts, rows)

    if field == "문형":
        item.pattern = value
    else:
        item.meaning = value
    item.checked_hash = item_hash(item.pattern, item.meaning)
    if rows:
        fix.note_lines = rows
        close(fix, value, now, "대기")
    else:
        close(fix, value, now, "적용함", "노트의 줄이 이미 같은 값이다")
    for sibling in fixes_of(session, item, only_open=True):
        if same_spot(fix, sibling):
            close(sibling, value, now, "해당 없음", "같은 칸의 다른 후보와 함께 고쳤다")
    sync_review(session, item)
    session.flush()
    return {"id": fix.id, "status": fix.status, "kind": "grammar", "grammar_id": item.id, "merged": False,
            "note_status": fix.note_status, "note_reason": fix.note_reason, "needs_review": item.needs_review}


# 노트에 적용할 목록과 적용한 결과

def pending(session: Session) -> list[dict[str, Any]]:
    items = []
    for fix in waiting_fixes(session):
        if not fix.note_lines:
            continue
        items.append({
            "id": fix.id, "label": str(fix.target), "field": fix.field, "from": fix.current, "to": fix.fixed,
            "note_status": fix.note_status, "lines": fix.note_lines,
        })
    return items


def record_results(session: Session, results: Any, now: datetime) -> dict[str, int]:
    """Mac의 명령이 알려 온 결과를 적는다. 적용하지 못한 것은 이유와 함께 남고 다음에 다시 해 본다."""
    if not isinstance(results, list):
        raise Invalid("results는 목록이다")
    counts = {"applied": 0, "failed": 0, "skipped": 0}
    for result in results:
        if not isinstance(result, dict) or type(result.get("id")) is not int or not isinstance(result.get("applied"), bool):
            raise Invalid("results의 줄은 id와 applied를 적는다")
        reason = result.get("reason")
        if reason is not None and not isinstance(reason, str):
            raise Invalid("reason은 글이다")
        fix = session.get(Fix, result["id"])
        if fix is None or fix.status != "고침" or fix.note_status not in WAITING:
            counts["skipped"] += 1
        elif result["applied"]:
            fix.note_status, fix.note_reason, fix.applied_at = "적용함", None, now
            counts["applied"] += 1
        else:
            fix.note_status, fix.note_reason = "적용 못 함", (reason or "").strip() or "노트의 줄이 승인할 때와 다르다"
            counts["failed"] += 1
    return counts

"""문형의 한자 표기와 후리가나 `grammar_detail`(39). 올리기, 사전 확인, 넣지 않은 것의 보고.

    python -m yomori.importer.grammar_detail [--rejected]

끝난 작업의 답을 지금의 사전으로 다시 보고, 받은 한자 표기와 후리가나의 수, 사전 확인에서 넣지 않은 수를 보여 준다.
`--rejected`는 넣지 않은 것과 그 까닭을 하나씩 보여 준다. 아무것도 고치지 않는다.

규칙은 `specs/workflow.md`의 "문법 노트"에, 지시문과 답의 모양은 `specs/agent-prompts.md`의 `grammar_detail`에 있다.
검사(`check_grammar`)가 끝난 문형만 묻는다. 검사가 오타를 찾으면 고친 뒤의 문형으로 다시 묻는다(`detail_hash`).
"""
import argparse
import logging
import re
from collections.abc import Iterable
from itertools import batched
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.engine import Connection
from sqlalchemy.orm import Session

from yomori.config import get_settings
from yomori.importer.grammar import CHECK_KIND, item_hash
from yomori.importer.parse import fingerprint
from yomori.importer.readings import hiragana, is_kana, is_kanji
from yomori.importer.report import ImportReport
from yomori.importer.tasks import ACTIVE_STATUSES
from yomori.jmdict.lookup import open_dictionary
from yomori.jmdict.models import DictForm
from yomori.models import GrammarItem, GrammarNote, Task

log = logging.getLogger(__name__)

KIND = "grammar_detail"
# 한 작업에 묶는 문형의 수. 2026-12-06에 실제 Hermes(gpt-5.6-luna, 설정대로의 추론)로 노트 하나(151)를 40, 40, 40, 31로 돌렸다.
# 고친 지시문으로 작업마다 13k~26k 토큰, 모두 77k 토큰, 5분 40초였다. 결과는 changes/archive/39-grammar-page에 있다.
GRAMMAR_DETAIL_BATCH = 40
# 이 태그가 붙은 한자 표기는 드묾이다. 드문 한자 표기, 옛 표기, 찾기에만 쓰는 표기.
RARE_TAGS = frozenset({"rK", "oK", "sK"})
KANJI_KEYS = ("text", "spelling", "lemma", "lemma_reading")
FURIGANA_KEYS = ("text", "reading", "lemma", "lemma_reading")
# 넣지 않은 까닭의 머리
KANJI_LABEL, FURIGANA_LABEL = "한자 표기", "후리가나"
# 한자의 자리에 오는 글자. 한자와 되풀이 부호.
KANJI_MARKS = frozenset("々〆ヶ")


def pattern_hash(pattern: str) -> str:
    """한자 표기와 후리가나가 기대는 문형의 지문. 문형이 바뀌면 다시 묻는다."""
    return fingerprint(pattern)


def is_kanji_char(char: str) -> bool:
    return is_kanji(char) or char in KANJI_MARKS


def runs(text: str) -> list[tuple[str, bool]]:
    """글을 가나와 한자의 덩어리로 나눈다. (덩어리, 한자인가)다. 가나도 한자도 아닌 글자가 있으면 빈 목록이다."""
    found: list[tuple[str, bool]] = []
    for char in text:
        if is_kanji_char(char):
            kanji = True
        elif is_kana(char):
            kanji = False
        else:
            return []
        if found and found[-1][1] == kanji:
            found[-1] = (found[-1][0] + char, kanji)
        else:
            found.append((char, kanji))
    return found


def ruby(text: str, reading: str) -> list[list[str]] | None:
    """한자 덩어리마다 그 읽기를 단 조각. 가나 덩어리의 읽기는 빈 글이다. 맞지 않거나 한자가 없으면 `None`이다.

    가나 덩어리는 읽기에 그대로 있어야 하고, 한자 덩어리마다 읽기에 한 글자 이상이 있어야 한다. (傍ら かたわら → 傍/かたわ, ら)
    """
    pieces = runs(text)
    if not reading or not any(kanji for _, kanji in pieces) or not all(is_kana(char) for char in reading):
        return None
    pattern = "".join("(.+?)" if kanji else re.escape(hiragana(piece)) for piece, kanji in pieces)
    found = re.fullmatch(pattern, hiragana(reading))
    if found is None:
        return None
    groups = iter(found.groups())
    return [[piece, next(groups) if kanji else ""] for piece, kanji in pieces]


def kanji_pieces(pieces: list[list[str]]) -> list[tuple[str, str]]:
    return [(base, reading) for base, reading in pieces if reading]


def dictionary_forms(connection: Connection, lemma: str, reading: str) -> list[tuple[bool, list[str], bool]]:
    """사전에서 그 한자 표기와 읽기의 (한자 표기가 흔한가, 태그, 가나 표기가 흔한가). 항목마다 하나다."""
    rows = connection.execute(
        select(DictForm.entry_id, DictForm.common, DictForm.tags)
        .where(DictForm.surface == lemma, DictForm.reading == reading, DictForm.is_kanji.is_(True))
    ).all()
    if not rows:
        return []
    kana = dict(connection.execute(
        select(DictForm.entry_id, DictForm.common).where(
            DictForm.entry_id.in_({row.entry_id for row in rows}), DictForm.surface == reading,
            DictForm.is_kanji.is_(False),
        )
    ).all())
    return [(row.common, row.tags or [], bool(kana.get(row.entry_id))) for row in rows]


def is_rare(forms: list[tuple[bool, list[str], bool]]) -> bool:
    """항목 하나라도 그 표기를 드물지 않게 쓰면 드묾이 아니다.

    드묾: 그 한자 표기에 `rK`, `oK`, `sK`가 붙었거나, 가나 표기는 흔한데 한자 표기는 흔하지 않은 것(39, 내 판단).
    뜻마다 붙는 `uk`는 보지 않는다.
    """
    return all(RARE_TAGS & set(tags) or (kana_common and not common) for common, tags, kana_common in forms)


def check_lemma(connection: Connection, written: str, reading: str, lemma: str, lemma_reading: str) -> list[list[str]]:
    """문형에 나온 꼴(`written`, 그 읽기 `reading`)이 사전형과 같은 한자, 같은 읽기로 이어지는지 본다.

    맞으면 후리가나의 조각을 돌려주고, 아니면 ValueError다.
    """
    pieces = ruby(written, reading)
    if pieces is None:
        raise ValueError(f"{written}에 {reading}을 맞춰 달 수 없다")
    lemma_pieces = ruby(lemma, lemma_reading)
    if lemma_pieces is None or kanji_pieces(lemma_pieces) != kanji_pieces(pieces):
        raise ValueError(f"{written}({reading})이 사전형 {lemma}({lemma_reading})의 꼴이 아니다")
    if not dictionary_forms(connection, lemma, lemma_reading):
        raise ValueError(f"사전에 없다: {lemma} {lemma_reading}")
    return pieces


def judge_kanji(pattern: str, entry: dict[str, str], connection: Connection) -> dict[str, Any]:
    text, spelling = entry["text"].strip(), entry["spelling"].strip()
    lemma, lemma_reading = entry["lemma"].strip(), entry["lemma_reading"].strip()
    if not text or not all(is_kana(char) for char in text):
        raise ValueError(f"한자 표기를 붙일 자리({text})가 가나가 아니다")
    if text not in pattern:
        raise ValueError(f"문형에 {text}가 없다")
    pieces = check_lemma(connection, spelling, text, lemma, lemma_reading)
    return {
        "text": text, "spelling": spelling, "lemma": lemma, "lemma_reading": lemma_reading, "ruby": pieces,
        "rare": is_rare(dictionary_forms(connection, lemma, lemma_reading)),
    }


def judge_furigana(pattern: str, entry: dict[str, str], connection: Connection) -> dict[str, Any]:
    text, reading = entry["text"].strip(), entry["reading"].strip()
    lemma, lemma_reading = entry["lemma"].strip(), entry["lemma_reading"].strip()
    if text not in pattern:
        raise ValueError(f"문형에 {text}가 없다")
    pieces = check_lemma(connection, text, reading, lemma, lemma_reading)
    return {"text": text, "reading": reading, "lemma": lemma, "lemma_reading": lemma_reading, "ruby": pieces}


def judge(
    pattern: str, answer: dict[str, Any], connection: Connection,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]:
    """문형 하나의 답을 사전으로 본다. (넣을 한자 표기, 넣을 후리가나, 넣지 않은 까닭)이다. 같은 것이 두 번 오면 하나만 둔다."""
    forms: list[dict[str, Any]] = []
    furigana: list[dict[str, Any]] = []
    reasons: list[str] = []
    for entries, kept, judge_one, key, label in (
        (answer["kanji"], forms, judge_kanji, "spelling", KANJI_LABEL),
        (answer["furigana"], furigana, judge_furigana, "reading", FURIGANA_LABEL),
    ):
        for entry in entries:
            try:
                found = judge_one(pattern, entry, connection)
            except ValueError as exc:
                reasons.append(f"{label}: {exc}")
                continue
            if not any((other["text"], other[key]) == (found["text"], found[key]) for other in kept):
                kept.append(found)
    return forms, furigana, reasons


def dictionary_ready(path: Path) -> bool:
    """사전이 표기의 태그(`dict_form.tags`)를 담았는가. 39 전에 만든 사전은 담지 않아 답을 넣을 수 없다."""
    if not path.is_file():
        return False
    with open_dictionary(path) as connection:
        columns = connection.exec_driver_sql("PRAGMA table_info(dict_form)").all()
    return any(column[1] == "tags" for column in columns)


def waiting_items(note: GrammarNote, busy: set[int]) -> list[GrammarItem]:
    """한자 표기를 물을 문형. 검사를 마쳤고(내가 고친 문형은 검사하지 않는다), 지금 문형으로 물은 적이 없다."""
    return [
        item for item in note.items
        if item.id not in busy and item.detail_hash != pattern_hash(item.pattern)
        and (item.edited or item.checked_hash == item_hash(item.pattern, item.meaning))
    ]


def enqueue_details(
    session: Session, *, run_id: int | None = None, report: ImportReport | None = None, skip_task: int | None = None,
) -> int:
    """검사가 끝난 노트의 문형에 `grammar_detail` 작업을 올린다. 올린 작업의 수다.

    넣기가 부르고, `check_grammar`의 답을 넣거나 그 작업이 실패로 굳을 때도 부른다. 그때는 그 작업(`skip_task`)이
    아직 "진행 중"이라 빼고 본다. 검사 작업이 남은 노트는 올리지 않는다. 그 작업이 끝날 때 다시 부른다.
    """
    if report is not None:
        report.tasks.setdefault(KIND, 0)
    # 사전을 다시 만들기 전에는 올리지 않는다. 올리면 답을 받고도 넣지 못해 실패로 굳고 넣을 때마다 다시 부른다.
    if not dictionary_ready(get_settings().dictionary_path):
        log.warning("사전에 표기의 태그가 없어 grammar_detail을 올리지 않는다. python -m yomori.jmdict.load로 다시 만든다")
        return 0
    session.flush()
    active = session.scalars(select(Task).where(
        Task.kind.in_((CHECK_KIND, KIND)), Task.status.in_(ACTIVE_STATUSES), Task.id != (skip_task or 0),
    )).all()
    checking = {note_id for task in active if task.kind == CHECK_KIND for note_id in (task.target or {}).get("grammar_note", [])}
    busy = {item_id for task in active if task.kind == KIND for item_id in (task.target or {}).get("grammar_item", [])}
    count = 0
    for note in session.scalars(select(GrammarNote).order_by(GrammarNote.id)):
        if note.id in checking:
            continue
        session.refresh(note)
        for chunk in batched(waiting_items(note, busy), GRAMMAR_DETAIL_BATCH):
            task = Task(
                kind=KIND, status="대기", origin="넣기", run_id=run_id,
                input={"note": note.title, "items": [
                    {"ref": ref, "pattern": item.pattern, "meaning": item.meaning} for ref, item in enumerate(chunk, 1)
                ]},
                target={"grammar_note": [note.id], "grammar_item": [item.id for item in chunk]},
            )
            session.add(task)
            count += 1
    if report is not None:
        report.tasks[KIND] += count
    session.flush()
    return count


def finished_answers(session: Session) -> Iterable[tuple[Task, dict[str, Any], dict[str, Any]]]:
    """끝난 작업의 (작업, 입력의 줄, 답). 같은 문형을 여러 번 물었으면 모두 나온다."""
    for task in session.scalars(select(Task).where(Task.kind == KIND, Task.status == "끝남").order_by(Task.id)):
        rows = task.input["items"]
        for answer in (task.output or {}).get("items", []):
            yield task, rows[answer["ref"] - 1], answer


def main() -> None:
    from yomori.db import make_engine

    parser = argparse.ArgumentParser(description="끝난 grammar_detail 작업의 답을 사전으로 다시 보고 수를 센다")
    parser.add_argument("--rejected", action="store_true", help="넣지 않은 것과 그 까닭을 하나씩 보인다")
    args = parser.parse_args()
    engine = make_engine()
    counts = {"tasks": set(), "items": 0, "kanji": 0, "kanji_rejected": 0, "furigana": 0, "furigana_rejected": 0}
    rejected: list[str] = []
    try:
        with Session(engine) as session, open_dictionary(get_settings().dictionary_path) as connection:
            for task, row, answer in finished_answers(session):
                counts["tasks"].add(task.id)
                counts["items"] += 1
                forms, furigana, reasons = judge(row["pattern"], answer, connection)
                counts["kanji"] += len(forms)
                counts["furigana"] += len(furigana)
                counts["kanji_rejected"] += sum(reason.startswith(KANJI_LABEL) for reason in reasons)
                counts["furigana_rejected"] += sum(reason.startswith(FURIGANA_LABEL) for reason in reasons)
                rejected += [f"{row['pattern']}: {reason}" for reason in reasons]
    finally:
        engine.dispose()
    print(f"작업 {len(counts['tasks'])}개, 문형 {counts['items']}개")
    print(f"한자 표기: 넣은 것 {counts['kanji']}, 넣지 않은 것 {counts['kanji_rejected']}")
    print(f"후리가나: 넣은 것 {counts['furigana']}, 넣지 않은 것 {counts['furigana_rejected']}")
    if args.rejected:
        for line in rejected:
            print(f"- {line}")


if __name__ == "__main__":
    main()

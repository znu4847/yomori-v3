"""메모 정리(`memo`)의 모양 검사와 결과 넣기.

입력과 출력의 모양은 `specs/agent-prompts.md`의 "메모 정리"에, 지시문은 `memo_prompt.py`에 있다.
`kinds.py`의 `HANDLERS`에 등록된다. `kinds.py`가 이 파일을 읽으므로 그쪽의 도우미는 함수 안에서 가져온다.
"""
import re
from copy import deepcopy
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from yomori import values
from yomori.config import get_settings
from yomori.importer.cards import add_provisional, link_missing_kanji, load_readings, reading_candidates
from yomori.importer.categorize import categorize_batches
from yomori.importer.parse import WordLine, split_glosses, unique_glosses
from yomori.importer.readings import hiragana, is_kanji, kana_only
from yomori.importer.relate import load_vocabulary, relate_batches
from yomori.importer.report import ImportReport
from yomori.importer.tasks import enqueue_tasks
from yomori.importer.words import ImportedWord, Source, check_word, raise_suspicions
from yomori.jmdict.lookup import lookup_with_connection, open_dictionary
from yomori.kanjidic.lookup import lookup_kanji
from yomori.models import Kanji, Memo, MemoLink, Run, Task, Word, WordGloss, make_gloss_key

KEYS = {"kind", "words", "covers", "body", "additions"}
WORD_NOTES = "단어 자료"
COVERS = "다루는 것"
# 뜻 맞추기의 입력에서 메모의 뜻과 단어장에 이미 있던 뜻을 가리키는 이름
MEMO_SOURCE = "메모/"
SAVED_SOURCE = "단어장"


# 셋째 줄의 이름. terra가 `다루는 것`을 `daru는 것`이라고 쓰는 일이 잦아서 `…는 것`이면 받는다.
COVERS_LINE = re.compile(r"^\S{0,8}는 것\s*[:：](.*)$")
KIND_LINE = re.compile(r"^종류\s*[:：](.*)$")


def body_head(body: str) -> tuple[str, str, list[str]] | None:
    """정리본의 첫 세 줄(이름, 종류, 다루는 것). 형식에 맞지 않으면 None이다."""
    lines = [line.strip() for line in body.split("\n") if line.strip()][:3]
    if len(lines) < 3 or not lines[0].startswith("# "):
        return None
    kind, covers = KIND_LINE.match(lines[1]), COVERS_LINE.match(lines[2])
    if kind is None or covers is None:
        return None
    parts = [part.strip() for part in covers[1].replace("、", ",").split(",")]
    return lines[0][2:].strip(), kind[1].strip(), [part for part in parts if part]


def tidy_head(body: str) -> str:
    """첫 세 줄의 이름을 형식의 글자로 맞춘다. 화면이 이 줄들을 글자 그대로 찾는다."""
    lines = body.split("\n")
    head = [index for index, line in enumerate(lines) if line.strip()][:3]
    for index, pattern, label in zip(head[1:], (KIND_LINE, COVERS_LINE), ("종류", COVERS)):
        lines[index] = f"{label}: {pattern.match(lines[index].strip())[1].strip()}"
    return "\n".join(lines)


def check_memo(task: Task, output: Any) -> None:
    from yomori.agent.kinds import expect, expect_keys, expect_list, is_text

    def filled(value: Any) -> bool:
        return is_text(value) and value.strip() != ""

    # 공통 지시문의 unsure를 덧붙여 오는 일이 있다. 있어도 받고, 쓰지 않는다.
    expect(isinstance(output, dict), "출력: 객체가 아니다")
    expect_keys({key: value for key, value in output.items() if key != "unsure"}, KEYS, "출력")
    kind = output["kind"]
    expect(is_text(kind) and kind in values.MEMO_KIND, f"kind는 {', '.join(values.MEMO_KIND)} 가운데 하나다")

    expect_list(output["words"], "words")
    seen = set()
    for index, word in enumerate(output["words"], 1):
        where = f"words의 {index}번째"
        expect(isinstance(word, dict), f"{where}: 객체가 아니다")
        expect_keys({key: value for key, value in word.items() if key != "unsure"}, {"surface", "reading", "glosses"}, where)
        expect(
            filled(word["surface"]) and not any(char.isspace() for char in word["surface"].strip()),
            f"{where}: surface는 띄어 쓰지 않은 표기다",
        )
        expect(is_text(word["reading"]) and kana_only(word["reading"].strip()), f"{where}: reading은 가나로만 적는다")
        expect_list(word["glosses"], f"{where}의 glosses")
        expect(all(filled(gloss) for gloss in word["glosses"]), f"{where}: glosses에 빈 뜻이 있다")
        key = word["surface"].strip(), word["reading"].strip()
        expect(key not in seen, f"{where}: 같은 표기와 읽기가 두 번 나온다")
        seen.add(key)

    covers = output["covers"]
    expect_keys(covers, {"kanji", "words"}, "covers")
    expect_list(covers["kanji"], "covers의 kanji")
    expect(
        all(is_text(char) and len(char) == 1 and is_kanji(char) for char in covers["kanji"]),
        "covers의 kanji는 한자 한 글자씩이다",
    )
    expect_list(covers["words"], "covers의 words")
    for index, word in enumerate(covers["words"], 1):
        where = f"covers의 words의 {index}번째"
        expect_keys(word, {"surface", "reading"}, where)
        expect(filled(word["surface"]) and filled(word["reading"]), f"{where}: surface와 reading이 비어 있다")

    expect_list(output["additions"], "additions")
    expect(all(filled(line) for line in output["additions"]), "additions에 빈 줄이 있다")

    body = output["body"]
    if kind == WORD_NOTES:
        expect(body is None or (is_text(body) and not body.strip()), "종류가 단어 자료이면 body는 null이다")
        expect(output["words"] != [], "종류가 단어 자료이면 words가 비어 있을 수 없다")
        return
    expect(filled(body), "종류가 단어 자료가 아니면 body를 쓴다")
    expect(
        body_head(body) is not None,
        'body의 첫 세 줄은 "# 이름", "종류: …", "다루는 것: …"이다',
    )


def amend_report(run: Run | None, change) -> None:
    """실행 기록의 보고를 고친다. JSON 열은 새 값으로 바꿔 넣어야 저장된다."""
    if run is None or not isinstance(run.report, dict) or "error" in run.report:
        return
    report = deepcopy(run.report)
    change(report)
    run.report = report


def keep_edited(run: Run | None, memo: Memo) -> None:
    note = "에이전트가 정리본을 다시 썼지만, 고쳐 둔 정리본을 덮지 않았다"
    amend_report(run, lambda report: report.setdefault("kept_edited", []).append(
        {"kind": "memo", "label": memo.slug, "note": note},
    ))


def clean_words(output: Any) -> list[tuple[str, str, list[str]]]:
    return [
        (
            word["surface"].strip(), word["reading"].strip(),
            unique_glosses(part for gloss in word["glosses"] for part in split_glosses(gloss)),
        )
        for word in output["words"]
    ]


def add_glosses(session: Session, task: Task, memo: Memo, word: Word, glosses: list[str]) -> bool:
    """이미 있는 단어에 메모의 뜻을 보탠다. 뜻이 달라졌으면 뜻 맞추기를 올리고 True를 돌려준다."""
    lines = list(session.scalars(
        select(WordGloss).where(WordGloss.word_id == word.id).order_by(WordGloss.position, WordGloss.id)
    ))
    have = {line.gloss_key for line in lines}
    added = [gloss for gloss in glosses if make_gloss_key(gloss) not in have]
    if not added:
        return False
    session.add_all(
        WordGloss(word=word, position=position, gloss=gloss, written_by="옮겨 적음")
        for position, gloss in enumerate(added, max((line.position for line in lines), default=0) + 1)
    )
    if not lines:
        return False

    # 맞추기는 줄을 줄일 뿐이고, 입력에 없는 표현이 단어에 있으면 넣지 않는다.
    # 그래서 대기 중인 맞추기는 지우고, 그 카드들의 뜻에 메모의 뜻을 더해 다시 올린다.
    sources = [{"card": SAVED_SOURCE, "glosses": [line.gloss for line in lines]}]
    for pending in session.scalars(select(Task).where(Task.kind == "merge_glosses", Task.status == "대기")):
        if (pending.target or {}).get("word") == [word.id]:
            sources = pending.input["sources"]
            session.delete(pending)
    payload = {
        "word": {"surface": word.surface, "reading": word.reading},
        "sources": [*sources, {"card": MEMO_SOURCE + memo.slug, "glosses": glosses}],
    }
    session.add(Task(
        kind="merge_glosses", input=payload, target={"word": [word.id]}, status="대기",
        origin=task.origin, run_id=task.run_id, intake_id=task.intake_id,
    ))
    word.agent_done = False
    return True


def create_words(
    session: Session, run: Run | None, memo: Memo, rows: list[tuple[str, str, list[str]]],
    report: ImportReport,
) -> list[Word]:
    """새 단어를 넣기의 단어와 같은 길로 보낸다. 사전 대조, 한자 연결, 임시 한자, 검사 작업이다."""
    source_name = MEMO_SOURCE + memo.slug
    imported = []
    with open_dictionary(get_settings().dictionary_path) as connection:
        for surface, reading, glosses in rows:
            word = Word(surface=surface, reading=reading, source="메모", source_memo=memo)
            session.add(word)
            session.add_all(
                WordGloss(word=word, position=position, gloss=gloss, written_by="옮겨 적음")
                for position, gloss in enumerate(glosses, 1)
            )
            candidates = lookup_with_connection(surface, connection)
            match = next((c for c in candidates if hiragana(c.reading) == hiragana(reading)), None)
            raise_suspicions(session, word, check_word(word, [], glosses, candidates, match), glosses)
            source = Source(source_name, lines=[WordLine(surface, reading, glosses)])
            imported.append(ImportedWord(word, {source_name: source}, glosses, candidates, match))
        session.flush()
        report.needs_review.extend(
            {"kind": "word", "id": item.word.id, "label": str(item.word), "note": item.word.review_note}
            for item in imported if item.word.needs_review
        )

        kanji = {row.char: row for row in session.scalars(select(Kanji))}
        add_provisional(session, kanji, imported, report)
        readings = load_readings(session)
        provisional = {
            char for item in imported for char in item.word.surface
            if char in kanji and kanji[char].status == "임시"
        }
        dictionary = lookup_kanji(provisional, connection)
        unknown = link_missing_kanji(session, imported, kanji, reading_candidates(kanji, readings, dictionary), {})
        words = {(item.word.surface, item.word.reading): item.word for item in imported}
        enqueue_tasks(session, run, words, imported, unknown, set(), kanji, readings, dictionary, report)
    created = [item.word for item in imported]
    # 옮긴 단어는 노트의 단어와 같은 단계를 거친다. 넣기는 노트의 단어만 올리므로 여기서 올린다.
    session.flush()
    batches = {"categorize": categorize_batches(session, created)}
    # v3 방식 B의 넣기에서는 관련어를 올리지 않는다(`importer/run.py`의 `save_notes`와 같다).
    if run is None or run.mode != "B":
        batches["relate"] = relate_batches(load_vocabulary(session), [word.id for word in created])
    for kind, payloads in batches.items():
        for ids, payload in payloads:
            session.add(Task(kind=kind, input=payload, target={"word": ids}, status="대기", origin="넣기", run=run))
            report.tasks[kind] = report.tasks.get(kind, 0) + 1
    return created


def link_covers(session: Session, memo: Memo, covers: Any) -> None:
    """"다루는 것"의 한자와 단어에 잇는다. 단어장에 없는 것에는 잇지 않는다. 지난번의 연결은 이번 것으로 바꾼다."""
    chars = list(dict.fromkeys(covers["kanji"]))
    kanji_ids = set(session.scalars(select(Kanji.id).where(Kanji.char.in_(chars)))) if chars else set()
    word_ids = set()
    for item in covers["words"]:
        surface, reading = item["surface"].strip(), hiragana(item["reading"].strip())
        for word in session.scalars(select(Word).where(Word.surface == surface)):
            if hiragana(word.reading) == reading:
                word_ids.add(word.id)

    for link in session.scalars(select(MemoLink).where(MemoLink.memo_id == memo.id, MemoLink.linked_by == COVERS)):
        if link.kanji_id in kanji_ids:
            kanji_ids.discard(link.kanji_id)
        elif link.word_id in word_ids:
            word_ids.discard(link.word_id)
        elif not link.edited:
            session.delete(link)
    session.add_all(MemoLink(memo=memo, kanji_id=kanji_id, linked_by=COVERS) for kanji_id in sorted(kanji_ids))
    session.add_all(MemoLink(memo=memo, word_id=word_id, linked_by=COVERS) for word_id in sorted(word_ids))


def link_word(session: Session, word: Word) -> None:
    """단어 하나를, 정리본의 "다루는 것"에 그 단어가 적힌 메모에 잇는다. 화면 입력의 메모 단계가 부른다.

    무엇을 다루는지는 그 메모의 가장 나중에 끝난 `memo` 작업의 답에 남아 있다. 견주는 법은 `link_covers`와 같다.
    그 단어의 한자가 "다루는 것"에 적혀 있는데 아직 이어져 있지 않으면 그것도 잇는다. 그 단어 때문에 생긴 임시 한자가
    이때 이어진다. 더하기만 하고 있는 연결은 건드리지 않는다.
    """
    chars = {char for char in word.surface if is_kanji(char)}
    reading = hiragana(word.reading)
    latest: dict[str, Task] = {}
    for task in session.scalars(select(Task).where(Task.kind == "memo", Task.status == "끝남").order_by(Task.id)):
        latest[task.input["slug"]] = task
    if not latest:
        return
    kanji = {row.char: row.id for row in session.scalars(select(Kanji).where(Kanji.char.in_(chars)))} if chars else {}
    for memo in session.scalars(select(Memo).where(Memo.slug.in_(latest)).order_by(Memo.id)):
        task = latest[memo.slug]
        # 원본이 바뀌어 넣지 않은 답, 내가 고친 정리본, 단어로 옮겨져 보이지 않는 메모는 보지 않는다.
        if memo.original != task.input["original"] or memo.edited or memo.kind in (None, WORD_NOTES):
            continue
        covers = task.output.get("covers") if isinstance(task.output, dict) else None
        if not isinstance(covers, dict):
            continue
        covered = any(
            item["surface"].strip() == word.surface and hiragana(item["reading"].strip()) == reading
            for item in covers.get("words", ())
        )
        wanted = [("word_id", word.id)] if covered else []
        wanted += [("kanji_id", kanji[char]) for char in dict.fromkeys(covers.get("kanji", ())) if char in kanji]
        for column, target in wanted:
            exists = session.scalar(select(MemoLink.id).where(
                MemoLink.memo_id == memo.id, getattr(MemoLink, column) == target, MemoLink.linked_by == COVERS,
            ))
            if exists is None:
                session.add(MemoLink(memo=memo, linked_by=COVERS, **{column: target}))


def apply_memo(session: Session, task: Task, output: Any) -> None:
    memo = session.scalar(select(Memo).where(Memo.slug == task.input["slug"]))
    # 받아 간 사이에 원본이 바뀐 메모에는 옛 원본으로 쓴 정리본을 넣지 않는다.
    # 넣기가 새 원본의 작업을 따로 올린다(정리본을 고쳐 둔 메모는 올리지 않는다).
    if memo is None or memo.original != task.input["original"]:
        return
    run = session.get(Run, task.run_id) if task.run_id is not None else None
    if memo.edited:
        keep_edited(run, memo)
        return

    # 넣기의 코드는 조회하기 전에 고친 것을 저절로 내보내는 세션을 전제로 한다.
    autoflush, session.autoflush = session.autoflush, True
    try:
        memo.kind = output["kind"]
        memo.body = tidy_head(output["body"]) if output["kind"] != WORD_NOTES else None
        memo.additions = [line.strip() for line in output["additions"]]

        rows = clean_words(output)
        existing = {
            (word.surface, word.reading): word
            for word in session.scalars(select(Word).where(Word.surface.in_([surface for surface, _, _ in rows])))
        } if rows else {}
        report = ImportReport()
        moved = []
        for surface, reading, glosses in rows:
            word = existing.get((surface, reading))
            if word is not None:
                if add_glosses(session, task, memo, word, glosses):
                    report.tasks["merge_glosses"] += 1
                moved.append({"memo": memo.slug, "word": str(word), "created": False})
        new_rows = [row for row in rows if (row[0], row[1]) not in existing]
        created = create_words(session, run, memo, new_rows, report) if new_rows else []
        moved.extend({"memo": memo.slug, "word": str(word), "created": True} for word in created)
        session.flush()
        link_covers(session, memo, output["covers"])
    finally:
        session.autoflush = autoflush

    def record(data: dict[str, Any]) -> None:
        run.created += len(created) + len(report.provisional_kanji)
        counts = data.setdefault("counts", {})
        for kind, count in (("word", len(created)), ("kanji", len(report.provisional_kanji))):
            counts.setdefault(kind, {}).setdefault("created", 0)
            counts[kind]["created"] += count
        data.setdefault("provisional_kanji", []).extend(report.provisional_kanji)
        data.setdefault("needs_review", []).extend(report.needs_review)
        tasks = data.setdefault("tasks", {})
        for kind, count in report.tasks.items():
            if count:
                tasks[kind] = tasks.get(kind, 0) + count
        if moved:
            data.setdefault("memo_words", []).extend(moved)
        if memo.additions:
            data.setdefault("memo_additions", []).append({"memo": memo.slug, "additions": memo.additions})

    amend_report(run, record)

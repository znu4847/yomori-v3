"""v3 비교 실험: 넣기마다의 숫자, 판정 표본, 판정, 올린 카드 파일. 명세 "API"의 "비교 실험".

고칠 후보, 관련어, 예문에는 넣기의 id가 없다. 넣기의 구간(그 넣기가 시작한 때부터 다음 넣기가 시작한 때 전까지)에
만들어진 것을 그 넣기의 것으로 친다. 실험은 방식마다 데이터 폴더가 따로이고 폴더마다 넣기가 하나다.
"""

import random
import re
import unicodedata
from datetime import datetime
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any

from sqlalchemy import and_, false, func, or_, select
from sqlalchemy.orm import Session

from yomori.agent.example import by_ref, judge
from yomori.db import utc_now
from yomori.routes import AGENT_ROUTE_MODES
from yomori.importer.parse import Notes, read_card_file
from yomori.importer.tasks import ACTIVE_STATUSES
from yomori.models import Example, Fix, Judgment, Kanji, Run, Task, ToolCall, Word, WordRelation

SAMPLE_SIZE = 10
TARGETS = ("fix", "relation", "example")
UPLOAD_SUFFIXES = (".md", ".txt")
TARGET_MODELS = {"fix": Fix, "relation": WordRelation, "example": Example}


class UploadError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


# 실험실: 넣기에 적는 모델과 공급자. Hermes의 인자로 가므로 `-`로 시작하는 것(다른 인자로 읽힌다)과 빈칸을 받지 않는다
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/@+-]{0,99}")
MEMO_LENGTH = 200


def lab_fields(form: Any) -> dict[str, str | None]:
    """올리기 폼의 `model`, `provider`, `memo`. 비었으면 None(모델과 공급자는 작업꾼의 기본값)이다."""
    fields: dict[str, str | None] = {}
    for key in ("model", "provider", "memo"):
        value = form.get(key)
        if value is not None and not isinstance(value, str):
            raise UploadError("bad_field", f"{key}는 글이어야 합니다")
        value = " ".join((value or "").split())
        if key != "memo" and value and not NAME.fullmatch(value):
            raise UploadError("bad_model", f"{key}는 영문자와 숫자로 시작하고 빈칸이 없는 100자 안쪽의 이름이어야 합니다")
        if key == "memo" and len(value) > MEMO_LENGTH:
            raise UploadError("bad_field", f"메모는 {MEMO_LENGTH}자까지입니다")
        fields[key] = value or None
    return fields


# 넣기의 구간과 그 안의 결과

def window(session: Session, run: Run) -> tuple[datetime | None, datetime | None]:
    """그 넣기가 시작한 때부터 다음에 시작한 넣기의 시작 전까지. 시작은 id가 아니라 시작한 때의 차례로 본다.

    v3 노트 넣기의 줄에 선 넣기는 먼저 만들어지고(id가 작고) 늦게 시작한다. 그 사이에 노트 폴더의 넣기가 먼저 시작할 수 있다.
    아직 시작하지 않은 넣기(시작한 때가 비었다)는 구간이 없고 다른 넣기의 구간도 자르지 않는다.
    """
    if run.started_at is None:
        return None, None
    following = session.scalar(select(func.min(Run.started_at)).where(
        Run.id != run.id, Run.started_at.is_not(None),
        or_(Run.started_at > run.started_at, and_(Run.started_at == run.started_at, Run.id > run.id)),
    ))
    return run.started_at, following


def in_window(column: Any, bounds: tuple[datetime | None, datetime | None]) -> list[Any]:
    start, end = bounds
    if start is None:
        return [false()]
    return [column >= start] + ([column < end] if end is not None else [])


def result_queries(session: Session, run: Run) -> dict[str, Any]:
    """넣기 하나의 결과(고칠 후보, 에이전트의 관련어, 에이전트의 예문)를 고르는 select. id 순이다."""
    bounds = window(session, run)
    return {
        # 단어와 한자의 후보만. 문법의 후보는 실험의 범위가 아니다
        "fix": select(Fix).where(
            or_(Fix.word_id.is_not(None), Fix.kanji_id.is_not(None)), *in_window(Fix.created_at, bounds),
        ).order_by(Fix.id),
        "relation": select(WordRelation).where(
            WordRelation.created_by == "에이전트", *in_window(WordRelation.created_at, bounds),
        ).order_by(WordRelation.id),
        "example": select(Example).where(
            Example.written_by == "에이전트", *in_window(Example.created_at, bounds),
        ).order_by(Example.id),
    }


def count(session: Session, query: Any) -> int:
    return session.scalar(select(func.count()).select_from(query.subquery())) or 0


# 넣기마다의 숫자

def local_time(value: datetime | None) -> str | None:
    return value.astimezone().isoformat(timespec="seconds") if value is not None else None


def card_count(run: Run) -> int:
    """그 넣기가 새로 넣거나 고친 한자 카드의 수. 단어에서 생긴 임시 한자는 한자로는 세어도 카드가 아니다."""
    report = run.report or {}
    counts = (report.get("counts") or {}).get("kanji") or {}
    changed = int(counts.get("created", 0)) + int(counts.get("updated", 0))
    return max(0, changed - len(report.get("provisional_kanji") or []))


def rejected_examples(session: Session, run: Run) -> int:
    """서버가 거절한 예문의 수. 에이전트의 거절된 `add_example`과, v2식 예문 작업의 답 가운데 검사에 어긋난 문장을 더한다.

    v2와 A에는 앞의 것이 없고, 카드만 든 B와 C에는 뒤의 것이 없다. B에 어휘가 섞여 온 넣기에는 둘 다 있다."""
    total = session.scalar(
        select(func.count()).select_from(ToolCall).join(Task, ToolCall.task_id == Task.id)
        .where(Task.run_id == run.id, ToolCall.tool == "add_example", ToolCall.ok.is_(False))
    ) or 0
    tasks = session.scalars(select(Task).where(
        Task.run_id == run.id, Task.kind == "example", Task.status == "끝남", Task.output.is_not(None),
    ))
    for task in tasks:
        rows = {row["ref"]: row for row in task.input.get("words", [])}
        for ref, answers in by_ref(task.output).items():
            if ref in rows:
                total += len(judge(rows[ref], answers)[1])
    return total


def judged(session: Session, run: Run, queries: dict[str, Any]) -> dict[str, list[int]]:
    """대상마다 [맞음, 맞음과 틀림의 수, 애매]. 지금 그 넣기의 구간에 드는 대상의 판정만 센다.
    성공률은 앞의 둘이다. 애매는 거기 들지 않고 따로 센다."""
    tally = {target: [0, 0, 0] for target in TARGETS}
    for target, query in queries.items():
        ids = query.with_only_columns(TARGET_MODELS[target].id).subquery()
        rows = session.execute(
            select(Judgment.verdict, func.count())
            .where(Judgment.run_id == run.id, Judgment.target == target, Judgment.target_id.in_(select(ids)))
            .group_by(Judgment.verdict)
        )
        for verdict, number in rows:
            if verdict == "애매":
                tally[target][2] += number
                continue
            tally[target][1] += number
            if verdict == "맞음":
                tally[target][0] += number
    return tally


def active_tasks(session: Session, run: Run) -> int:
    """그 넣기의 작업 가운데 대기와 진행 중인 것. 뒤에서 도는 종류(예문 등)도 센다."""
    return session.scalar(select(func.count()).select_from(Task).where(
        Task.run_id == run.id, Task.status.in_(ACTIVE_STATUSES),
    )) or 0


def ended_at(session: Session, run: Run) -> datetime | None:
    """실험에서 넣기가 끝난 때. 예문까지 그 넣기의 작업이 모두 끝났을 때만 있고, 작업이 끝난 가장 늦은 때다.

    `run.finished_at`은 뒤에서 도는 종류를 기다리지 않고 채워지므로(`close_finished_runs`) 쓰지 않는다.
    작업이 없는 넣기는 `run.finished_at`(오류로 멈춘 넣기는 비어 있으니 시작한 때)이다.
    """
    if run.report is None or active_tasks(session, run):
        return None
    last = session.scalar(select(func.max(Task.finished_at)).where(Task.run_id == run.id))
    return last or run.finished_at or run.started_at


def busy_run(session: Session) -> Run | None:
    """아직 작업이 남은 넣기. 있으면 새 넣기를 받지 않는다. 결과를 시각 구간으로 가르므로 겹치면 섞인다."""
    return session.scalar(
        select(Run).join(Task, Task.run_id == Run.id).where(Task.status.in_(ACTIVE_STATUSES))
        .order_by(Run.id).limit(1)
    )


def prompt_versions(session: Session, run: Run) -> str | None:
    """그 넣기의 작업이 부를 때 쓴 지시문의 판. 방식의 판(`A-1`, `B-2`)이 있으면 그것, 없으면 `v2`다.
    B 넣기에도 v2로 도는 종류(`kanji_meaning` 들)가 있어서 그것은 빼고 보인다. 아직 부른 작업이 없으면 None."""
    versions = set(session.scalars(select(Task.prompt_version).where(
        Task.run_id == run.id, Task.prompt_version.is_not(None),
    ).distinct()))
    own = sorted(versions - {"v2"})
    return ", ".join(own) if own else ("v2" if versions else None)


def models_used(session: Session, run: Run) -> list[str]:
    """그 넣기의 작업이 실제로 부른 모델(작업꾼이 알린 것). 넣기에 모델을 정하지 않았을 때 기본값이 무엇이었는지 보인다."""
    return sorted(session.scalars(select(Task.model).where(
        Task.run_id == run.id, Task.model.is_not(None),
    ).distinct()))


def summarize(session: Session, run: Run) -> dict[str, Any]:
    calls = select(ToolCall.ok).join(Task, ToolCall.task_id == Task.id).where(Task.run_id == run.id).subquery()
    tool_calls = session.scalar(select(func.count()).select_from(calls)) or 0
    tool_refused = session.scalar(select(func.count()).select_from(calls).where(calls.c.ok.is_(False))) or 0
    finished = ended_at(session, run)
    end = finished or utc_now()
    queries = result_queries(session, run)
    return {
        "run_id": run.id, "mode": run.mode, "model": run.model, "provider": run.provider,
        "models_used": models_used(session, run),
        "prompt_version": prompt_versions(session, run), "memo": run.memo,
        "started_at": local_time(run.started_at), "finished_at": local_time(finished),
        "active_tasks": active_tasks(session, run), "error": (run.report or {}).get("error"),
        "cards": card_count(run), "tokens": run.tokens,
        "seconds": max(0, int((end - run.started_at).total_seconds())),
        "tool_calls": tool_calls, "tool_refused": tool_refused,
        "fixes": count(session, queries["fix"]),
        "examples": count(session, queries["example"]),
        "examples_rejected": rejected_examples(session, run),
        "relations": count(session, queries["relation"]),
        "judged": judged(session, run, queries),
    }


def all_runs(session: Session) -> list[dict[str, Any]]:
    # v3 노트 넣기: 줄에 서 있거나 취소한, 시작하지 않은 넣기는 견줄 숫자가 없어 뺀다
    return [summarize(session, run) for run in session.scalars(
        select(Run).where(Run.started_at.is_not(None)).order_by(Run.id.desc())
    )]


# 판정 표본

def pick(ids: list[int], seed: int) -> list[int]:
    """넣기의 id를 씨앗으로 열 개를 고른다. 종류마다 새로 씨앗을 심어 한쪽의 수가 다른 쪽의 표본을 바꾸지 않는다."""
    if len(ids) <= SAMPLE_SIZE:
        return list(ids)
    return sorted(random.Random(seed).sample(ids, SAMPLE_SIZE))


def word_label(word: Word | None) -> str:
    return f"{word.surface} {word.reading}" if word is not None else "(지운 단어)"


def fix_row(fix: Fix) -> dict[str, Any]:
    label = word_label(fix.word) if fix.word_id is not None else (fix.kanji.char if fix.kanji else "(지운 한자)")
    return {"target_id": fix.id, "label": label, "field": fix.field, "current": fix.current,
            "suggestion": fix.suggestion, "reason": fix.reason, "found_by": fix.found_by}


def relation_row(relation: WordRelation) -> dict[str, Any]:
    return {"target_id": relation.id, "label": f"{word_label(relation.word_a)} ↔ {word_label(relation.word_b)}",
            "kind": relation.kind, "note": relation.note}


def example_row(example: Example) -> dict[str, Any]:
    return {"target_id": example.id, "label": word_label(example.word), "sentence": example.sentence,
            "reading": example.reading, "korean": example.korean, "unsure": example.unsure}


def sample(session: Session, run: Run) -> dict[str, Any]:
    queries = result_queries(session, run)
    verdicts = {
        (row.target, row.target_id): row.verdict
        for row in session.scalars(select(Judgment).where(Judgment.run_id == run.id))
    }
    fixes = session.scalars(queries["fix"]).all()
    relation_ids = pick(session.scalars(queries["relation"].with_only_columns(WordRelation.id)).all(), run.id)
    example_ids = pick(session.scalars(queries["example"].with_only_columns(Example.id)).all(), run.id)
    relations = session.scalars(select(WordRelation).where(WordRelation.id.in_(relation_ids)).order_by(WordRelation.id))
    examples = session.scalars(select(Example).where(Example.id.in_(example_ids)).order_by(Example.id))
    rows = {
        "fix": [fix_row(fix) for fix in fixes],
        "relation": [relation_row(relation) for relation in relations],
        "example": [example_row(example) for example in examples],
    }
    for target, items in rows.items():
        for item in items:
            item["verdict"] = verdicts.get((target, item["target_id"]))
    return {"run_id": run.id, "mode": run.mode, "finished": ended_at(session, run) is not None, **rows}


# 판정


def save_judgment(session: Session, run_id: int, target: str, target_id: int, verdict: str) -> Judgment | None:
    """판정을 저장한다. 같은 대상이면 덮어쓴다. 넣기나 대상이 없으면 None이다."""
    if session.get(Run, run_id) is None or session.get(TARGET_MODELS[target], target_id) is None:
        return None
    row = session.scalar(select(Judgment).where(
        Judgment.run_id == run_id, Judgment.target == target, Judgment.target_id == target_id,
    ))
    if row is None:
        row = Judgment(run_id=run_id, target=target, target_id=target_id)
        session.add(row)
    row.verdict, row.created_at = verdict, utc_now()
    session.commit()
    return row


# 올린 카드 파일

def note_name(filename: str) -> str:
    """노트 폴더에 둘 이름. 넣기는 폴더 맨 위의 숫자로 시작하는 `.md`만 카드 파일로 읽는다(`parse.word_files`)."""
    name = unicodedata.normalize("NFC", PureWindowsPath(PurePosixPath(filename).name).name).strip()
    stem, suffix = Path(name).stem.strip(), Path(name).suffix.lower()
    if suffix not in UPLOAD_SUFFIXES or not stem or stem.startswith("."):
        raise UploadError("bad_file", ".md나 .txt 파일만 넣을 수 있습니다")
    if not stem[0].isdigit():
        stem = "0000-" + stem
    return stem + ".md"


def card_text(filename: str, data: bytes) -> tuple[str, str]:
    """(둘 이름, 글). 카드가 하나도 없으면 `no_cards`다."""
    name = note_name(filename)
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise UploadError("bad_file", "UTF-8로 읽지 못했습니다") from None
    notes = Notes()
    read_card_file(name, text, set(), notes)
    if not notes.cards:
        raise UploadError("no_cards", "파일에 카드가 없습니다. 카드는 '## 한자 뜻'으로 시작합니다")
    return name, text

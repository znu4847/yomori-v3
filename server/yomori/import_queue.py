"""v3 노트 넣기: 워크플로(넣기 하나)의 줄, 형식을 묻는 동안의 초안, 목록과 워크플로 요약. 명세 "v3 워크플로".

줄
- 화면에서 넣은 노트는 실행 기록(`Run`)을 `queue="queued"`, 시작한 때 없이 만들어 줄에 세운다. 차례는 줄에 선 때와 id다.
- 서버 안의 스레드(`QueueRunner`) 하나가 줄을 돌린다. 몇 초마다, 그리고 노트를 받거나 취소할 때 깨어 `start_next`를 부른다.
  작업꾼은 줄을 모른다. 서버나 작업꾼을 다시 띄워도 줄은 데이터베이스에 있어 이어진다.
- 다음 것은 넣기의 잠금(`import_lock`)을 쥐고, 앞 넣기의 작업이 종류를 가리지 않고(예문까지) 하나도 대기나 진행 중으로
  남지 않았을 때(`busy_run`이 없을 때)만 시작한다. `finished_at`은 예문을 세지 않으므로 보지 않는다.
- 시작은 `queued`인 것만 `started`로 바꾸는 한 줄의 UPDATE로 정한다. 취소도 같은 식이라 둘이 겹쳐도 하나만 된다.
- 넣다가 오류가 나면 그 넣기를 오류로 두고(작업이 남지 않으니 줄을 막지 않는다) 다음 것을 시작한다.
  시작한 뒤 넣기를 마치기 전에 서버가 멈춘 것은 다음에 서버가 뜰 때 오류로 둔다(`recover`).
"""

import logging
import threading
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy import func, null, select, update
from sqlalchemy.orm import Session, sessionmaker

from yomori import routes, values
from yomori.api.imports import import_lock
from yomori.config import Settings, get_settings
from yomori.db import utc_now
from yomori.experiment import active_tasks, busy_run, count, ended_at, local_time, models_used, result_queries
from yomori.importer.parse import UPLOADS
from yomori.importer.report import ImportReport
from yomori.importer.run import run_import
from yomori.importer.tasks import ACTIVE_STATUSES
from yomori import usage
from yomori.models import Run, Task, ToolCall
from yomori.trace import response_count
from yomori.note_format import FOLDERS, read_as

log = logging.getLogger(__name__)

PASTE_NOTE = "붙여넣은 글"
# 서버를 다시 띄울 때 넣기를 마치지 못한 넣기에 적는 까닭
INTERRUPTED = "넣는 도중 서버가 멈췄습니다"


# 단계. 명세 "v3 워크플로": 형식과 상관없이 읽기 → 검사 → 합치기 → 한자 정보 → 관련어 → 예문.
# "한자 정보"는 예전의 "임시 한자"다(2026-12-13 이름만 바꿨다). 키 `provisional`은 관리 화면과 맞춰 그대로 둔다.
# 읽기는 작업이 없다(서버가 노트를 읽어 단어장에 넣는다). 나머지는 그 넣기의 작업을 종류로 나눠 센다.
# B(카드 에이전트)의 `card_agent`(카드 한 장)와 C(단어 에이전트)의 `word_agent`(단어 한 묶음)는 검사, 관련어, 예문을 한 작업으로 한다. 세 단계에
# 모두 넣어 센다. C의 한자 정보는 한자마다 `kanji_agent` 하나가 맡는다.
STEPS = (
    ("read", "읽기", ()),
    ("check", "검사", ("check_words", "reading_type", "card_agent", "word_agent")),
    ("merge", "합치기", ("merge_glosses",)),
    ("provisional", "한자 정보", ("kanji_meaning", "kanji_readings", "kanji_agent")),
    ("relate", "관련어", ("relate", "recheck_relations", "card_agent", "word_agent")),
    ("example", "예문", ("example", "card_agent", "word_agent")),
)


# 형식을 묻는 동안의 초안. 서버의 메모리에 한 시간 둔다. 서버를 다시 띄우면 사라지고 404다(다시 올린다).

DRAFT_SECONDS = 3600


@dataclass
class Draft:
    id: str
    text: str
    note: str
    source: str
    mode: str
    probabilities: dict[str, float] | None
    created: float = field(default_factory=time.monotonic)
    run_id: int | None = None
    # 같은 초안의 등록을 하나씩 한다. 초안 전체의 잠금은 짧게만 쥔다
    lock: threading.Lock = field(default_factory=threading.Lock)


drafts: dict[str, Draft] = {}
drafts_lock = threading.Lock()


def drop_old_drafts(now: float) -> None:
    for key in [key for key, draft in drafts.items() if now - draft.created > DRAFT_SECONDS]:
        del drafts[key]


def save_draft(text: str, note: str, source: str, mode: str, probabilities: dict[str, float] | None) -> Draft:
    with drafts_lock:
        drop_old_drafts(time.monotonic())
        draft = Draft(uuid.uuid4().hex, text, note, source, mode, probabilities)
        drafts[draft.id] = draft
        return draft


# 줄에 세우기, 취소, 시작

def register(
    session: Session, *, text: str, note: str, source: str, format: str, mode: str, words: int,
    probabilities: dict[str, float] | None, decided_by: str | None = None, threshold: float | None = None,
) -> Run:
    run = Run(
        mode=mode, source=source, note=note, format=format, note_text=text, note_words=words,
        # 시작한 때는 비워 둔다. None을 주면 열의 기본값(지금)이 들어가므로 SQL의 NULL로 준다
        probabilities=probabilities, format_decided_by=decided_by, format_threshold=threshold,
        queue="queued", queued_at=utc_now(),
        started_at=null(),
    )
    session.add(run)
    session.commit()
    return run


def position(session: Session, run: Run) -> int | None:
    """줄에서 몇 번째인가(1부터). 줄에 서 있지 않으면 None."""
    if run.queue != "queued":
        return None
    ahead = session.scalar(select(func.count()).select_from(Run).where(
        Run.queue == "queued",
        (Run.queued_at < run.queued_at) | ((Run.queued_at == run.queued_at) & (Run.id < run.id)),
    )) or 0
    return ahead + 1


def cancel(session: Session, run: Run) -> bool:
    """대기 중일 때만 취소한다. 시작과 겹쳐도 둘 중 하나만 되게 상태를 보고 바꾼다."""
    changed = session.execute(
        update(Run).where(Run.id == run.id, Run.queue == "queued").values(queue="canceled")
    ).rowcount
    session.commit()
    session.refresh(run)
    return changed == 1


def note_file(run: Run) -> str:
    """노트 폴더 안에 둘 자리(`.uploads/<형식 폴더>/<이름>.md`). 같은 이름의 파일을 다시 넣으면 덮어쓴다."""
    stem = f"{PASTE_NOTE} {run.id}" if run.source == "paste" else run.note.rsplit(".", 1)[0]
    return f"{UPLOADS}/{FOLDERS[run.format]}/{stem}.md"


# 노트의 글은 바이트 그대로 다룬다. 글로 읽으면 줄바꿈(CRLF)이 바뀌어 넣기가 둔 노트를 알아보지 못하고, 되살린 노트도 달라진다.
# UTF-8이 아닌 바이트도 그대로 되살리도록 surrogateescape로 글에 담는다(실행 기록의 JSON)

def unbytes(data: bytes) -> str:
    return data.decode("utf-8", "surrogateescape")


def note_bytes(run: Run) -> bytes:
    return (run.note_text or "").encode("utf-8", "surrogateescape")


def place_note(session: Session, notes_dir: Path, run: Run) -> None:
    """노트를 `.uploads/<형식 폴더>/`에 둔다. 같은 이름은 덮어쓰고, 다른 형식 폴더에 있던 같은 이름은 지운다
    (노트 하나는 한 형식으로만 읽는다). 두기 전의 글을 먼저 실행 기록에 남긴다(`note_before`)."""
    target = note_file(run)
    name = target.rsplit("/", 1)[1]
    places = [f"{UPLOADS}/{folder}/{name}" for folder in FOLDERS.values()]
    run.note_before = {
        place: (unbytes((notes_dir / place).read_bytes()) if (notes_dir / place).is_file() else None)
        for place in places
    }
    session.commit()
    try:
        (notes_dir / target).parent.mkdir(parents=True, exist_ok=True)
        for place in places:
            if place != target:
                (notes_dir / place).unlink(missing_ok=True)
        (notes_dir / target).write_bytes(note_bytes(run))
    except OSError:
        put_back(notes_dir, run)
        raise


def put_back(notes_dir: Path, run: Run) -> None:
    """노트 폴더를 그 넣기가 노트를 두기 전으로 되돌린다. 그래야 다음 넣기가 실패한 노트를 읽지 않는다.

    없던 자리는 그 넣기의 글이 그대로 있을 때만 지운다(그 사이에 다른 것이 바뀌었으면 둔다). 기록이 없으면 손대지 않는다.
    """
    for place, text in (run.note_before or {}).items():
        path = notes_dir / place
        try:
            if text is not None:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(text.encode("utf-8", "surrogateescape"))
            elif path.is_file() and path.read_bytes() == note_bytes(run):
                path.unlink()
        except (OSError, ValueError):
            log.exception("노트를 되돌리지 못했다: %s", path.name)


def start_next(session: Session, settings: Settings | None = None) -> Run | None:
    """줄의 맨 앞 것을 시작한다. 시작한(오류로 끝난 것도) 넣기, 시작하지 않았으면 None이다."""
    # 줄이 비었거나 앞 넣기가 돌고 있으면 잠금을 쥐지 않는다. 그 사이에 온 노트 폴더의 넣기가 잠금 때문에 막히지 않게 한다
    if session.scalar(select(Run.id).where(Run.queue == "queued").limit(1)) is None or busy_run(session) is not None:
        session.rollback()
        return None
    if not import_lock.acquire(blocking=False):
        return None
    try:
        if busy_run(session) is not None:
            return None
        run = session.scalar(
            select(Run).where(Run.queue == "queued").order_by(Run.queued_at, Run.id).limit(1)
        )
        if run is None:
            return None
        claimed = session.execute(
            update(Run).where(Run.id == run.id, Run.queue == "queued").values(queue="started", started_at=utc_now())
        ).rowcount
        session.commit()
        session.refresh(run)
        if claimed != 1:
            return None
        settings = settings or get_settings()
        try:
            if end_all_excluded(session, run):
                return run
            if not settings.notes_dir.is_dir():
                raise RuntimeError(f"노트 폴더가 없다: {settings.notes_dir}")
            place_note(session, settings.notes_dir, run)
            run_import(session, settings, run=run)
        except Exception as exc:
            log.warning("넣기 #%s를 넣다가 오류가 났다: %s", run.id, exc)
            session.rollback()
            run = session.get(Run, run.id)
            put_back(settings.notes_dir, run)
            run.note_before = None
            if run.report is None or not run.report.get("error"):
                run.report = {"error": str(exc) or type(exc).__name__}
            session.commit()
            return run
        # 넣기를 마쳤다. 되돌릴 기록을 비운다. 비우지 못해도 넣은 노트를 되돌리지 않는다(recover는 결과가 있는 넣기를 보지 않는다)
        try:
            run.note_before = None
            session.commit()
        except Exception:
            log.exception("넣기 #%s의 되돌릴 기록을 비우지 못했다", run.id)
            session.rollback()
        return run
    finally:
        import_lock.release()


# 노트의 단어와 표현이 모두 표기에 한자가 없을 때 남기는 까닭. 명세 "v3 워크플로"의 "1. 읽기"
ALL_EXCLUDED = "표기에 한자가 든 항목이 없어 후속 작업 없이 끝냈습니다"


def end_all_excluded(session: Session, run: Run) -> bool:
    """읽은 항목이 모두 표기에 한자가 없으면 노트를 두지도 넣지도 않고 바로 끝낸다(줄은 막지 않는다).

    실행 기록에는 뺀 항목과 까닭을 남긴다. 끝냈으면 True다. 한자 카드는 카드 자체가 남아 해당하지 않는다.
    """
    if run.format is None or run.note_text is None:
        return False
    reading = read_as(run.format, note_file(run).rsplit("/", 1)[1], run.note_text)
    if not reading.all_excluded:
        return False
    # 형식 오류와 저절로 고친 것도 넣기처럼 남긴다. 뺀 항목과는 따로다
    report = ImportReport(unreadable=reading.rejected, fixed=reading.fixed, excluded=reading.excluded)
    run.report = {**asdict(report), "ended": ALL_EXCLUDED}
    run.finished_at = utc_now()
    session.commit()
    return True


def recover(session: Session, settings: Settings | None = None) -> None:
    """서버가 뜰 때 한 번. 줄에서 시작했지만 넣기를 마치지 못한(실행 기록에 결과가 없는) 넣기를 오류로 둔다.

    같은 서버 안에서 넣기는 잠금을 쥐고 하므로, 뜰 때 결과가 없는 것은 앞의 서버가 넣다가 멈춘 것이다.
    그 넣기가 노트를 두기 전의 글(`note_before`)로 노트 폴더를 되돌린다. 앞 넣기의 같은 이름의 노트도 되살아난다.
    """
    settings = settings or get_settings()
    for run in session.scalars(select(Run).where(Run.queue == "started", Run.report.is_(None))):
        run.report = {"error": INTERRUPTED}
        put_back(settings.notes_dir, run)
        run.note_before = None
    session.commit()


class QueueRunner:
    """줄을 돌리는 스레드. 몇 초마다, 그리고 `wake`를 부르면 깨어 줄의 맨 앞 것을 시작해 본다."""

    def __init__(self, sessions: sessionmaker[Session], interval: float = 2.0):
        self.sessions, self.interval = sessions, interval
        self.event, self.stopping = threading.Event(), threading.Event()
        self.thread: threading.Thread | None = None

    def start(self) -> None:
        self.thread = threading.Thread(target=self.loop, name="yomori-import-queue", daemon=True)
        self.thread.start()

    def stop(self) -> None:
        self.stopping.set()
        self.event.set()
        if self.thread is not None:
            self.thread.join(timeout=30)

    def wake(self) -> None:
        self.event.set()

    def loop(self) -> None:
        try:
            with self.sessions() as session:
                recover(session)
        except Exception:
            log.exception("줄을 되살리다가 오류가 났다")
        while not self.stopping.is_set():
            self.event.clear()
            try:
                with self.sessions() as session:
                    # 오류로 끝난 것이나 새로 할 작업이 없는 것은 줄을 막지 않는다. 바로 다음 것을 본다
                    while not self.stopping.is_set() and start_next(session) is not None:
                        pass
            except Exception:
                log.exception("줄을 돌리다가 오류가 났다")
            self.event.wait(self.interval)


# 상태와 요약

def latest_started(session: Session) -> int | None:
    """가장 늦게 시작한 넣기의 id. 줄의 넣기는 id가 작아도 늦게 시작할 수 있어 시작한 때의 차례로 본다."""
    return session.scalar(
        select(Run.id).where(Run.started_at.is_not(None)).order_by(Run.started_at.desc(), Run.id.desc()).limit(1)
    )


def status(session: Session, run: Run) -> tuple[str, str | None]:
    """(상태, 오류의 까닭 한 줄). queued, running, done, error, canceled.

    done은 그 넣기의 작업이 종류를 가리지 않고(예문까지) 하나도 대기나 진행 중으로 남지 않은 것이다.
    """
    if run.queue == "canceled":
        return "canceled", None
    if run.queue == "queued":
        return "queued", None
    report = run.report or {}
    if report.get("error"):
        return "error", str(report["error"]).strip().splitlines()[0] if str(report["error"]).strip() else "오류"
    if run.report is None:
        # 넣는 중이다. 같은 서버 안의 넣기는 잠금을 쥐고 하고 한 번에 하나다. 잠금이 없거나 더 늦은 넣기가 있으면
        # 넣다가 멈춘 것이다(노트 폴더의 넣기는 `recover`가 고치지 않는다).
        if import_lock.locked() and latest_started(session) == run.id:
            return "running", None
        return "error", "넣기가 끝나지 않고 멈췄습니다"
    return ("running" if active_tasks(session, run) else "done"), None


def task_counts(session: Session, run: Run) -> dict[str, tuple[int, int, int]]:
    """종류마다 (전체, 끝남, 대기와 진행 중)."""
    rows = session.execute(
        select(Task.kind, Task.status, func.count()).where(Task.run_id == run.id).group_by(Task.kind, Task.status)
    )
    counts: dict[str, list[int]] = {}
    for kind, state, number in rows:
        row = counts.setdefault(kind, [0, 0, 0])
        row[0] += number
        if state == "끝남":
            row[1] += number
        if state in ACTIVE_STATUSES:
            row[2] += number
    return {kind: (row[0], row[1], row[2]) for kind, row in counts.items()}


def steps(session: Session, run: Run, state: str) -> list[dict[str, Any]]:
    """단계마다 {key, label, state, done, total}. state는 done, current, todo, none(그 노트에 없는 단계)이다.

    아직 넣지 않았으면(대기, 넣는 중, 넣다가 오류) 어느 단계가 있을지 모르므로 수는 null이다.
    """
    def row(key: str, label: str, step_state: str, done: int | None = None, total: int | None = None) -> dict[str, Any]:
        return {"key": key, "label": label, "state": step_state, "done": done, "total": total}

    if run.report is None or run.report.get("error") or state in ("queued", "canceled"):
        reading = "current" if state in ("running", "error") else "todo"
        return [row(key, label, reading if key == "read" else "todo") for key, label, _ in STEPS]
    counts = task_counts(session, run)
    result = [row("read", "읽기", "done")]
    # 방식 C는 한자 에이전트가 먼저 돈다(`agent/queue.py`). 그것이 남은 동안은 "한자 정보"가 지금의 단계이고,
    # 단어를 보는 에이전트가 기다리는 검사는 아직 할 일이다.
    current_found = False
    kanji_first = counts.get("kanji_agent", (0, 0, 0))[2] > 0
    for key, label, kinds in STEPS[1:]:
        total = sum(counts.get(kind, (0, 0, 0))[0] for kind in kinds)
        done = sum(counts.get(kind, (0, 0, 0))[1] for kind in kinds)
        active = sum(counts.get(kind, (0, 0, 0))[2] for kind in kinds)
        if total == 0:
            step_state = "none"
        elif not active:
            step_state = "done"
        elif not current_found and (not kanji_first or key == "provisional"):
            step_state, current_found = "current", True
        else:
            step_state = "todo"
        result.append(row(key, label, step_state, done, total))
    return result


def current_step(rows: list[dict[str, Any]]) -> dict[str, Any] | None:
    found = next((row for row in rows if row["state"] == "current"), None)
    return {key: found[key] for key in ("key", "label", "done", "total")} if found else None


def word_count(run: Run) -> int | None:
    """단어 수. 화면에서 넣은 노트는 읽어 본 수, 노트 폴더의 넣기는 넣기가 읽은 단어 수다. 모르면 None."""
    if run.note_words is not None:
        return run.note_words
    counts = ((run.report or {}).get("counts") or {}).get("word")
    if run.source == "folder" and counts:
        return sum(int(counts.get(action, 0)) for action in ("created", "updated", "skipped"))
    return None


def elapsed(session: Session, run: Run, state: str) -> int | None:
    """걸린 시간(초). 돌고 있으면 지금까지, 끝났으면 예문까지 끝난 때까지다. 대기, 취소, 오류는 모른다(None)."""
    if run.started_at is None or state not in ("running", "done"):
        return None
    end = ended_at(session, run) if state == "done" else None
    return max(0, int(((end or utc_now()) - run.started_at).total_seconds()))


def excluded(run: Run) -> dict[str, Any] | None:
    """표기에 한자가 없어 뺀 항목. {count, surfaces, items, kept}. 아직 읽지 않았거나 읽다가 오류가 났으면 None.

    화면에서 넣은 노트는 그 노트의 것만 센다(넣기는 노트 폴더 전체를 읽는다). items는 빼기 전에 읽은 단어 수,
    kept는 남은 처리 대상의 수다. 노트 폴더의 넣기는 폴더 전체의 것이고, kept는 넣기가 본 단어(표기와 읽기마다 하나),
    items는 거기에 뺀 수를 더한 것이다. 이 기록을 두기 전의 넣기는 None이다.
    """
    report = run.report
    if not report or report.get("error") or "excluded" not in report:
        return None
    entries = report["excluded"] or []
    if run.source != "folder":
        file = note_file(run)
        entries = [entry for entry in entries if entry.get("file") == file]
    surfaces = [str(entry.get("surface", "")) for entry in entries]
    if run.source != "folder" and run.note_words is not None:
        items = run.note_words
        kept = max(0, items - len(surfaces))
    else:
        kept = word_count(run) or 0
        items = kept + len(surfaces)
    return {"count": len(surfaces), "surfaces": surfaces, "items": items, "kept": kept}


def summary(session: Session, run: Run) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """(목록의 한 줄, 단계들)."""
    state, reason = status(session, run)
    rows = steps(session, run, state)
    item = {
        "id": run.id, "note": run.note, "source": run.source, "format": run.format, "mode": run.mode,
        "words": word_count(run), "status": state, "position": position(session, run),
        "step": current_step(rows) if state == "running" else None,
        "started_at": local_time(run.started_at), "elapsed_s": elapsed(session, run, state),
        "tokens": run.tokens if run.started_at is not None else None, "error": reason,
        "excluded_count": (found := excluded(run)) and found["count"],
    }
    return item, rows


def all_items(session: Session) -> list[dict[str, Any]]:
    """워크플로 하나가 한 줄, 최근 것(id가 큰 것)이 위다."""
    return [summary(session, run)[0] for run in session.scalars(select(Run).order_by(Run.id.desc()))]


def model_of(session: Session, run: Run) -> str | None:
    if run.model:
        return run.model
    used = models_used(session, run)
    return ", ".join(used) if used else None


def result(session: Session, run: Run) -> dict[str, int | None]:
    """끝난 워크플로 전체의 결과. 고칠 후보, 에이전트의 예문과 관련어는 넣기의 구간에 생긴 것이다(비교 실험과 같다)."""
    queries = result_queries(session, run)
    counts = ((run.report or {}).get("counts") or {}).get("word") or {}
    return {
        "fixes": count(session, queries["fix"]),
        "words_added": int(counts["created"]) if "created" in counts else None,
        "examples": count(session, queries["example"]),
        "relations": count(session, queries["relation"]),
    }


def route_of(session: Session, run: Run) -> dict[str, Any] | None:
    """그 넣기가 간 길: 방식과 형식의 표(`yomori/routes.py`)가 고른 에이전트와, 그 넣기가 올린 작업의 수.

    형식이 하나인 넣기(화면)는 그 형식의 줄, 형식이 섞인 넣기(노트 폴더, 실험실)는 그 방식의 모든 줄을 따른다.
    섞인 넣기에서 표에 없는 형식(B의 어휘와 표현)은 `plain`에 적는다. v2의 작업으로 간다.
    에이전트가 맡지 않는 방식(v2, A)은 None이다. 표를 읽을 뿐이고 여기서 정하는 것은 없다.
    작업을 올리기 전(줄에서 기다림, 노트를 읽는 중)이거나 올리지 못하고 끝난 넣기(오류, 멈춤)는 수가 None이다.
    """
    formats = [run.format] if run.format else list(values.NOTE_FORMAT)
    kinds = list(dict.fromkeys(kind for format in formats for kind in routes.agents_for(run.mode, format)))
    if not kinds:
        return None
    report = run.report
    counts: dict[str, int] | None = None
    if report is not None and not report.get("error") and not report.get("ended"):
        found = dict(session.execute(
            select(Task.kind, func.count()).where(Task.run_id == run.id, Task.kind.in_(kinds)).group_by(Task.kind)
        ).all())
        counts = {kind: found.get(kind, 0) for kind in kinds}
    return {
        "agents": [{"kind": kind, "count": counts[kind] if counts is not None else None} for kind in kinds],
        "plain": [format for format in formats if not routes.agents_for(run.mode, format)],
    }


def agent_work(session: Session, run: Run) -> dict[str, int | None]:
    """에이전트가 한 일(명세 "워크플로 탭"). 단계가 나뉘지 않는 방식(B, C)의 화면이 단계 줄 대신 보인다. 도는 중에도 센다.
    - words_checked: 끝난 작업의 마지막 답(`output.words_checked`)을 더한 것. 그런 답이 하나도 없으면 None.
      카드 에이전트(B)와 단어 에이전트(C)가 답에 적는다. 한자 에이전트의 답에는 없다
    - kanji_checked: 끝난 한자 에이전트 작업의 수(작업 하나가 한자 하나를 맡는다). 한자 에이전트의 작업이 없는
      넣기(B, 표에 한자 에이전트가 없는 형식)는 None
    - fixes, relations, examples: 결과 요약과 같다(`result_queries`, 넣기의 구간에 생긴 것)
    - reading_types: 받아들여진 `set_reading_type` 호출(`tool_call.ok`)
    - calls, refused: 그 넣기의 작업이 부른 도구 호출(`tool_call`)과 그 가운데 거절된 것(`ok`가 거짓)
    - responses: 모델 응답 수(`trace.response_count`, 에이전트 흐름의 Hermes 메시지). 응답을 가를 수 있는 기록이
      하나도 없으면(Hermes의 기록을 읽지 못했거나 아직 응답이 없다) None
    """
    task_ids = list(session.scalars(select(Task.id).where(Task.run_id == run.id)))
    kanji_tasks = dict(session.execute(
        select(Task.status, func.count()).where(Task.run_id == run.id, Task.kind == routes.KANJI_AGENT)
        .group_by(Task.status)
    ).all())
    outputs = session.scalars(select(Task.output).where(
        Task.run_id == run.id, Task.status == "끝남", Task.output.is_not(None),
    ))
    checked = [output["words_checked"] for output in outputs
               if isinstance(output, dict) and type(output.get("words_checked")) is int]
    calls = select(ToolCall).where(ToolCall.task_id.in_(task_ids))
    responses = response_count(session, task_ids)
    queries = result_queries(session, run)
    return {
        "words_checked": sum(checked) if checked else None,
        "kanji_checked": kanji_tasks.get("끝남", 0) if kanji_tasks else None,
        "fixes": count(session, queries["fix"]),
        "reading_types": count(session, calls.where(ToolCall.tool == "set_reading_type", ToolCall.ok.is_(True))),
        "relations": count(session, queries["relation"]),
        "examples": count(session, queries["example"]),
        "calls": count(session, calls),
        "refused": count(session, calls.where(ToolCall.ok.is_(False))),
        "responses": responses or None,
    }


def workflow(session: Session, run: Run) -> dict[str, Any]:
    item, rows = summary(session, run)
    state = item["status"]
    head = {key: item[key] for key in (
        "id", "note", "source", "format", "mode", "words", "status", "position", "started_at", "elapsed_s", "tokens", "error",
    )}
    report = run.report or {}
    return {
        **head, "usage": usage.of_run(session, run.id), "model": model_of(session, run), "probabilities": run.probabilities,
        "format_decided_by": run.format_decided_by, "format_threshold": run.format_threshold,
        "excluded": excluded(run), "ended": report.get("ended") if not report.get("error") else None,
        "route": route_of(session, run),
        "steps": rows, "result": result(session, run) if state == "done" else None,
        "work": agent_work(session, run),
    }

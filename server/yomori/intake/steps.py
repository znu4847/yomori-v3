"""화면에서 넣은 단어가 거치는 단계. 단계를 넘기는 곳은 이 파일 하나다.

단계는 여섯이다(`values.INTAKE_STEP`). `specs/workflow.md`의 "뒤에서 하는 일"을 따른다.
단계마다 "시작"이 하나 있고 `STARTERS`에 모여 있다. 시작은 그 단계에서 코드가 할 일을 하고,
에이전트가 할 일이 남으면 작업을 큐에 올린 뒤 True를 돌려준다. 그 작업이 끝나면 큐가
`task_settled`를 부르고 다음 단계로 넘어간다. 그 자리에서 끝났으면 False를 돌려주고 바로 다음 단계로 간다.

카테고리와 관련 단어는 넣기와 같은 입력을 단어 하나로 만들어 올리고, 메모는 코드로 잇는다.
"""
import logging
from collections.abc import Callable
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from yomori import values
from yomori.agent.memo import link_word
from yomori.config import get_settings
from yomori.importer.cards import add_provisional, link_missing_kanji, load_readings, reading_candidates
from yomori.importer.categorize import categorize_batches
from yomori.importer.readings import hiragana, is_kanji
from yomori.importer.relate import load_vocabulary, relate_batches
from yomori.importer.report import ImportReport
from yomori.importer.example import enqueue_examples
from yomori.importer.tasks import ACTIVE_STATUSES, HOLDING_TASKS, kanji_meaning_row, number_words, reading_type_row, word_input
from yomori.importer.words import ImportedWord
from yomori.jmdict.lookup import lookup_with_connection, open_dictionary
from yomori.jmdict.pos import pos_names
from yomori.kanjidic.lookup import has_kanji_dictionary, lookup_kanji
from yomori.models import Category, Intake, Kanji, Task, Word, WordCategory, WordGloss, WordKanji, make_gloss_key

log = logging.getLogger(__name__)

STEPS = values.INTAKE_STEP
# 아직 끝나지 않은 줄. "대기"는 저장하지 않지만(주소가 바꿔서 준다) 값의 목록에 있으므로 함께 본다.
ACTIVE = ("진행 중", "대기")
# 단어를 "처리 중"으로 붙잡아 두는 줄. 불가인 줄은 다시 시도하거나 닫을 때까지 붙잡는다.
HOLDING = (*ACTIVE, "불가")
# write_gloss에 싣는 사전의 뜻풀이 수. 뜻이 수십 개인 말(かける)이 있다.
MAX_SENSES = 10
# 에이전트가 쓴 뜻은 셋까지만 넣는다(공통 지시문).
MAX_GLOSSES = 3

VERIFY_FAILED = "웹에서 확인하다가 오류가 났다. 단어는 저장하지 않았다"
WORD_GONE = "단어가 지워져 더 처리하지 않았다"

Starter = Callable[[Session, Intake, Word, datetime], bool]


def step_index(step: str | None) -> int:
    """여섯 단계 가운데 몇 번째인가. 1부터다. 단계가 비어 있으면 0이다."""
    return STEPS.index(step) + 1 if step else 0


def step_error(step: str | None) -> str:
    if step is None:
        return "처리하다가 오류가 났다. 단어는 저장되어 있다"
    return f"{step} 단계에서 오류가 났다. 단어는 저장되어 있다"


def queue_task(
    session: Session, intake: Intake, kind: str, payload: Any, target: dict[str, list] | None, now: datetime,
) -> Task:
    task = Task(
        kind=kind, input=payload, target=target, status="대기", origin="화면 입력", intake=intake, created_at=now,
    )
    session.add(task)
    return task


def word_glosses(session: Session, word: Word) -> list[str]:
    return list(session.scalars(
        select(WordGloss.gloss).where(WordGloss.word_id == word.id).order_by(WordGloss.position, WordGloss.id)
    ))


def add_glosses(session: Session, word: Word, glosses: list[str]) -> None:
    """에이전트가 쓴 뜻을 넣는다. 맞춤 꼴이 같은 것은 앞의 것만 두고, 셋까지만 넣는다."""
    unique: dict[str, str] = {}
    for gloss in glosses:
        gloss = " ".join(gloss.split())
        unique.setdefault(make_gloss_key(gloss), gloss)
    session.add_all(
        WordGloss(word=word, position=position, gloss=gloss, written_by="에이전트")
        for position, gloss in enumerate(list(unique.values())[:MAX_GLOSSES], 1)
    )


def attach_categories(session: Session, word: Word, category_ids: list[int]) -> None:
    """창에서 고른 카테고리를 내가 부여한 것으로 붙인다. 그 사이에 지워진 카테고리는 건너뛴다."""
    if not category_ids:
        return
    found = {row.id: row for row in session.scalars(select(Category).where(Category.id.in_(category_ids)))}
    for category_id in dict.fromkeys(category_ids):
        if category_id in found:
            session.add(WordCategory(word=word, category=found[category_id], assigned_by="나"))


def find_words(session: Session, surface: str) -> dict[str, Word]:
    """단어장에서 표기가 같은 단어. 읽기는 가타카나를 히라가나로 바꿔서 견준다."""
    words = session.scalars(select(Word).where(Word.surface == surface).order_by(Word.id))
    found: dict[str, Word] = {}
    for word in words:
        found.setdefault(hiragana(word.reading), word)
    return found


def has_active_task(session: Session, word_id: int) -> bool:
    targets = session.scalars(select(Task.target).where(*HOLDING_TASKS))
    return any(word_id in (target or {}).get("word", []) for target in targets)


# 1. 뜻 쓰기

def start_write_gloss(session: Session, intake: Intake, word: Word, now: datetime) -> bool:
    # 웹에서 확인한 단어는 뜻이 이미 있다. 그 사이에 노트에서 뜻이 들어온 단어도 그대로 둔다.
    if word_glosses(session, word):
        return False
    with open_dictionary(get_settings().dictionary_path) as connection:
        candidates = lookup_with_connection(word.surface, connection)
    candidate = next((c for c in candidates if hiragana(c.reading) == hiragana(word.reading)), None)
    if candidate is None:
        raise LookupError(f"사전에 {word.surface} {word.reading}이 없다")
    payload = {
        **word_input(word), "pos": pos_names(candidate.pos),
        "senses": [{"en": glosses} for glosses in candidate.glosses[:MAX_SENSES]],
    }
    queue_task(session, intake, "write_gloss", payload, {"word": [word.id]}, now)
    return True


# 2. 한자 연결

def start_link_kanji(session: Session, intake: Intake, word: Word, now: datetime) -> bool:
    """표기의 한자마다 연결을 만든다. 넣기의 코드(`importer/cards.py`)를 그대로 쓴다.

    카드가 없는 한자는 이때 임시로 만든다. 연결이 한자를 가리켜야 하기 때문이다. 뜻은 다음 단계에서 채운다.
    읽기 종류는 코드가 먼저 정하고, 정하지 못한 것이 있으면 `reading_type` 작업을 올린다.
    """
    chars = list(dict.fromkeys(char for char in word.surface if is_kanji(char)))
    if not chars:
        return False
    kanji = {row.char: row for row in session.scalars(select(Kanji).where(Kanji.char.in_(chars)))}
    item = ImportedWord(word, {}, [], [], None)
    add_provisional(session, kanji, [item], ImportReport())
    session.flush()

    provisional = [char for char in chars if kanji[char].status == "임시"]
    dictionary = {}
    if provisional:
        with open_dictionary(get_settings().dictionary_path) as connection:
            if has_kanji_dictionary(connection):
                dictionary = lookup_kanji(provisional, connection)
    readings = load_readings(session)
    link_missing_kanji(session, [item], kanji, reading_candidates(kanji, readings, dictionary), {})
    session.flush()

    # 다시 시도할 때는 연결이 이미 있다. 그래서 새로 만든 것이 아니라 지금 `모름`인 것을 본다.
    unknown = session.scalar(select(WordKanji.id).where(
        WordKanji.word_id == word.id, WordKanji.reading_type == "모름", WordKanji.edited.is_(False),
    ).limit(1))
    if unknown is None:
        return False
    payload = {"words": number_words([reading_type_row(word, readings)])}
    queue_task(session, intake, "reading_type", payload, {"word": [word.id]}, now)
    return True


# 3. 임시 한자

def start_provisional_kanji(session: Session, intake: Intake, word: Word, now: datetime) -> bool:
    """이 단어에 든 임시 한자 가운데 뜻이 빈 것을 `kanji_meaning` 작업으로 채운다.

    넣기가 올린 작업이 이미 그 한자를 다루고 있으면 다시 올리지 않고 기다리지도 않는다.
    """
    chars = list(dict.fromkeys(char for char in word.surface if is_kanji(char)))
    if not chars:
        return False
    empty = {
        row.char for row in session.scalars(select(Kanji).where(Kanji.char.in_(chars), Kanji.status == "임시"))
        if not row.meaning and not row.edited
    }
    if empty:
        for target in session.scalars(select(Task.target).where(
            Task.kind == "kanji_meaning", Task.status.in_(ACTIVE_STATUSES),
        )):
            empty.difference_update((target or {}).get("kanji", []))
    todo = [char for char in chars if char in empty]
    if not todo:
        return False
    with open_dictionary(get_settings().dictionary_path) as connection:
        dictionary = lookup_kanji(todo, connection) if has_kanji_dictionary(connection) else {}
    example = [{**word_input(word), "glosses": word_glosses(session, word)}]
    payload = {"kanji": [kanji_meaning_row(char, dictionary, example) for char in todo]}
    queue_task(session, intake, "kanji_meaning", payload, {"kanji": todo}, now)
    return True


# 4. 카테고리

def start_categorize(session: Session, intake: Intake, word: Word, now: datetime) -> bool:
    """그 단어 하나의 `categorize`를 올린다. 입력은 넣기의 묶음과 같은 모양이다.

    창에서 고른 카테고리는 등록할 때 내가 부여한 것으로 붙어 있다. 에이전트의 답은 그것을 지우지 않고 그 위에 붙인다.
    고를 카테고리가 하나도 없으면 올리지 않고 넘어간다.
    """
    batches = categorize_batches(session, [word])
    for ids, payload in batches:
        queue_task(session, intake, "categorize", payload, {"word": ids}, now)
    return bool(batches)


# 5. 메모

def start_link_memos(session: Session, _intake: Intake, word: Word, _now: datetime) -> bool:
    """코드로 한다. 정리본의 "다루는 것"에 그 단어가 적힌 메모에 잇는다."""
    link_word(session, word)
    return False


# 6. 관련 단어

def start_relate(session: Session, intake: Intake, word: Word, now: datetime) -> bool:
    """그 단어의 `relate`를 올린다. 후보는 지금의 단어장에서 모은다. 후보가 없으면 올리지 않고 넘어간다."""
    batches = relate_batches(load_vocabulary(session), [word.id])
    for ids, payload in batches:
        queue_task(session, intake, "relate", payload, {"word": ids}, now)
    return bool(batches)


STARTERS: dict[str, Starter] = {
    "뜻 쓰기": start_write_gloss,
    "한자 연결": start_link_kanji,
    "임시 한자": start_provisional_kanji,
    "카테고리": start_categorize,
    "메모": start_link_memos,
    "관련 단어": start_relate,
}


def run_from(session: Session, intake: Intake, index: int, now: datetime) -> None:
    """`index`번째(0부터) 단계부터 차례로 돌린다. 작업을 올린 단계에서 멈추고, 끝까지 갔으면 줄을 끝낸다."""
    word = intake.word
    if word is None:
        intake.status, intake.reason = "불가", WORD_GONE
        return
    for name in STEPS[index:]:
        intake.step = name
        try:
            # 단계의 코드가 깨져도 앞 단계에서 넣은 것은 남아야 한다. 그 단계가 고친 것만 되돌린다.
            with session.begin_nested():
                waiting = STARTERS[name](session, intake, word, now)
        except Exception:
            log.exception("화면 입력 %s(%s)의 %s 단계가 깨졌다", intake.id, intake.surface, name)
            intake.status, intake.reason = "불가", step_error(name)
            return
        if waiting:
            return
    session.flush()
    intake.status, intake.reason = "끝남", None
    word.agent_done = not has_active_task(session, word.id)
    # 여섯 단계가 끝난 뒤에 예문을 올린다. 단계가 아니어서 이 단어를 처리 중으로 붙잡지 않는다.
    # 여기서 깨져도 단계의 결과는 남는다. 예문은 다음 넣기가 올린다.
    try:
        with session.begin_nested():
            enqueue_examples(session, [word], origin="화면 입력", now=now)
    except Exception:
        log.exception("화면 입력 %s(%s)의 예문을 올리지 못했다", intake.id, intake.surface)


def begin(session: Session, intake: Intake, now: datetime) -> None:
    """등록한 자리에서 부른다. 사전에 있는 단어는 첫 단계부터, 없는 단어는 웹 확인부터다."""
    if intake.word is None:
        queue_task(session, intake, "verify_word", {"surface": intake.surface}, None, now)
    else:
        run_from(session, intake, 0, now)


def refuse(intake: Intake, reason: str) -> None:
    """넣지 않기로 했다. 웹에서도 확인하지 못한 말이다."""
    intake.status, intake.reason = "불가", reason


def hold_words(session: Session, task: Task) -> None:
    # 큐는 남은 작업이 없는 단어의 처리를 끝난 것으로 본다. 단계가 남은 단어는 아직 처리 중이다.
    word_ids = (task.target or {}).get("word", [])
    if not word_ids:
        return
    held = set(session.scalars(select(Intake.word_id).where(
        Intake.word_id.in_(word_ids), Intake.status.in_(HOLDING),
    )))
    if held:
        for word in session.scalars(select(Word).where(Word.id.in_(held))):
            word.agent_done = False


def task_settled(session: Session, task: Task, status: str, now: datetime) -> None:
    """큐가 작업을 끝남이나 실패로 굳힌 뒤에 부른다. 화면 입력의 작업이면 단계를 넘기거나 불가로 둔다."""
    hold_words(session, task)
    if task.intake_id is None:
        return
    intake = session.get(Intake, task.intake_id)
    if intake is None or intake.status not in ACTIVE:
        return
    if status == "실패":
        intake.status = "불가"
        intake.reason = VERIFY_FAILED if intake.word_id is None else step_error(intake.step)
        return
    session.flush()
    others = session.scalar(select(Task.id).where(
        Task.intake_id == intake.id, Task.status.in_(ACTIVE_STATUSES),
    ).limit(1))
    if others is None and intake.step is not None:
        run_from(session, intake, STEPS.index(intake.step) + 1, now)


def word_gone(intake: Intake) -> bool:
    """저장했던 단어가 지워졌는가. 사전에 없던 말도 웹 확인을 지나 단어가 생기면 단계가 적힌다."""
    return intake.word_id is None and (intake.in_dict or intake.step is not None)


def failure_reason(intake: Intake) -> str | None:
    # 멈춘 뒤에 단어가 지워졌으면 "단어는 저장되어 있다"는 이유가 맞지 않는다.
    return WORD_GONE if word_gone(intake) else intake.reason


def can_retry(session: Session, intake: Intake) -> bool:
    """멈춘 단계부터 다시 돌릴 수 있는가. 웹에서 확인해 넣지 않기로 한 것과 단어가 지워진 것은 다시 돌리지 않는다."""
    if intake.status != "불가":
        return False
    if intake.word_id is not None:
        return True
    if word_gone(intake):
        return False
    last = session.scalar(select(Task.status).where(Task.intake_id == intake.id).order_by(Task.id.desc()).limit(1))
    return last in (None, "실패")


def retry(session: Session, intake: Intake, now: datetime) -> None:
    intake.status, intake.reason = "진행 중", None
    if intake.word is None:
        queue_task(session, intake, "verify_word", {"surface": intake.surface}, None, now)
    else:
        run_from(session, intake, max(step_index(intake.step) - 1, 0), now)


def dismiss(session: Session, intake: Intake) -> None:
    """불가인 줄을 지운다. 저장된 단어는 지우지 않고, 붙잡아 둔 "처리 중"을 푼다."""
    word = intake.word
    session.delete(intake)
    session.flush()
    if word is not None and not word.agent_done:
        held = session.scalar(select(Intake.id).where(
            Intake.word_id == word.id, Intake.status.in_(HOLDING),
        ).limit(1))
        if held is None and not has_active_task(session, word.id):
            word.agent_done = True

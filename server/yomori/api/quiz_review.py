"""복습 일정(간격 반복). 단어마다 단계와 다음 복습 날을 두고, 퀴즈의 답이 들어올 때마다 고친다.

날은 서버의 시각(서버 기기의 시간대)으로 센다. 화면을 여는 기기의 시각은 보지 않는다. 날은 그 시간대의 자정에 바뀐다.
"""
from collections.abc import Callable
from datetime import date, datetime, timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from yomori.models import ReviewNewWord, ReviewSetting, ReviewState

# 단계마다 다음 복습까지의 날 수. 처음 나온 단어와 틀린 단어는 0단계(하루 뒤)다. 끝 단계에서 맞히면 끝 단계에 머문다.
INTERVALS = (1, 3, 7, 14, 30, 60)

# 지금 시각. 시험에서 바꿔 끼운다. 시간대가 붙은 서버의 시각이다.
clock: Callable[[], datetime] = lambda: datetime.now().astimezone()


def today() -> date:
    """서버의 시각으로 오늘."""
    return clock().date()


def record(session: Session, word_id: int, right: bool, on: date | None = None) -> ReviewState:
    """푼 답 하나로 그 단어의 복습 상태를 고친다. 유형은 가리지 않는다.

    - 처음 나온 단어는 맞혔든 틀렸든 0단계에서 시작한다(하루 뒤)
    - 틀리면 0단계로 돌아간다(하루 뒤)
    - 기한이 된 단어를 풀면(맞혔든 틀렸든) 그날을 `reviewed_on`에 남긴다. 하루 상한이 오늘 푼 복습을 센다
    - 맞히면 기한이 된 단어만 한 단계 오른다. 기한 전에 맞힌 것(오늘 이미 오르거나 틀린 단어도)은 그대로 둔다.
      그래서 하루에 한 단계만 오르고, 다른 묶음에서 자주 나온 단어가 간격을 건너뛰지 않는다
    """
    on = on or today()
    state = session.scalar(select(ReviewState).where(ReviewState.word_id == word_id))
    if state is None:
        state = ReviewState(word_id=word_id, stage=0, due=on + timedelta(days=INTERVALS[0]))
        session.add(state)
    elif not right:
        if state.due <= on:
            state.reviewed_on = on
        state.stage, state.due = 0, on + timedelta(days=INTERVALS[0])
    elif state.due <= on:
        state.reviewed_on = on
        state.stage = min(state.stage + 1, len(INTERVALS) - 1)
        state.due = on + timedelta(days=INTERVALS[state.stage])
    return state


def due_words(session: Session, on: date | None = None) -> list[tuple[int, date]]:
    """기한이 된 단어와 그 기한. 오래 지난 것이 앞이다. 처리 중이거나 확인 필요인 단어도 든다(거르는 것은 부르는 쪽이다)."""
    on = on or today()
    return [
        (word_id, due) for word_id, due in session.execute(
            select(ReviewState.word_id, ReviewState.due).where(ReviewState.due <= on)
            .order_by(ReviewState.due, ReviewState.word_id)
        )
    ]


# 설정의 범위. 새 단어는 0(들이지 않는다)부터, 하루 상한은 1부터다.
NEW_PER_DAY = (0, 100)
DAILY_CAP = (1, 500)


def setting(session: Session) -> ReviewSetting:
    """오늘의 복습의 설정. 줄이 없으면(마이그레이션 0014가 넣는다) 기본값으로 만든다."""
    found = session.get(ReviewSetting, 1)
    if found is None:
        found = ReviewSetting(id=1, new_per_day=10, daily_cap=50)
        session.add(found)
        session.flush()
    return found


def reviewed_today(session: Session, on: date) -> int:
    """오늘 기한이 된 채로 푼 단어의 수. 하루 상한에서 뺀다."""
    return session.scalar(select(func.count()).select_from(ReviewState).where(ReviewState.reviewed_on == on)) or 0


def new_word_rows(session: Session, on: date) -> tuple[list[ReviewNewWord], bool]:
    """오늘 들인 새 단어의 줄(들인 차례)과, 지난 날의 줄을 지웠는가. 풀지 않은 지난 날의 단어는 다시 새 단어가 된다.

    지울 것이 없으면 쓰지 않는다. 오늘의 복습의 수를 읽을 때마다 쓰기 잠금을 잡지 않게 한다.
    """
    old = session.scalar(select(ReviewNewWord.id).where(ReviewNewWord.day < on).limit(1)) is not None
    if old:
        session.execute(delete(ReviewNewWord).where(ReviewNewWord.day < on))
    return list(session.scalars(select(ReviewNewWord).where(ReviewNewWord.day == on).order_by(ReviewNewWord.id))), old


def has_state(session: Session, word_ids: list[int]) -> set[int]:
    """복습 상태가 있는(퀴즈에 한 번이라도 나온) 단어."""
    if not word_ids:
        return set()
    return set(session.scalars(select(ReviewState.word_id).where(ReviewState.word_id.in_(word_ids))))


def due_ahead(session: Session, on: date, days: int = 7) -> list[tuple[date, list[int]]]:
    """내일부터 `days`일 동안 날마다 기한이 되는 단어. 처리 중이거나 확인 필요인 단어도 든다(거르는 것은 부르는 쪽이다)."""
    ahead: dict[date, list[int]] = {on + timedelta(days=day): [] for day in range(1, days + 1)}
    for word_id, due in session.execute(
        select(ReviewState.word_id, ReviewState.due)
        .where(ReviewState.due > on, ReviewState.due <= on + timedelta(days=days))
    ):
        ahead[due].append(word_id)
    return list(ahead.items())

"""테스트가 함께 쓰는 값."""
from importlib.util import find_spec

# TestClient의 이벤트 루프. uvloop이 있으면 쓴다.
BACKEND_OPTIONS = {"use_uvloop": find_spec("uvloop") is not None}


def end_kanji_agents(session):
    """v3 방식 C: 대기 중인 한자 에이전트(`kanji_agent`)를 끝난 것으로 둔다. 큐는 그것이 다 끝나야 단어를 보는
    에이전트를 준다. 한자 에이전트를 보지 않는 시험이 쓴다."""
    from sqlalchemy import select

    from yomori.db import utc_now
    from yomori.models import Task

    ended = list(session.scalars(select(Task).where(Task.kind == "kanji_agent", Task.status == "대기")))
    for task in ended:
        task.status, task.finished_at = "끝남", utc_now()
    session.commit()
    return ended

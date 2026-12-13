"""v3 방식 B의 한자 에이전트 `kanji_agent`의 검사와 넣기. 지시문은 `kanji_agent_prompt.py`에 있다.

에이전트는 뜻과 음훈을 쓰기 도구(`yomori/tools.py`의 `set_kanji_meaning`, `set_kanji_readings`)로 이미 넣었다.
마지막 답은 보고일 뿐이라 넣을 것이 없다. 다만 채울 것(`fill`)을 도구로 넣지 않고 끝냈다는 답은 받지 않는다.
"""
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, object_session

from yomori.agent.kanji_agent_prompt import MEANING, READINGS
from yomori.agent.kinds import HANDLERS, Handler, expect, expect_keys, is_text
from yomori.config import get_settings
from yomori.models import Kanji, KanjiReading, Task, ToolCall

KIND = "kanji_agent"
# 채울 것마다 그것을 넣는 도구
SETTERS = {MEANING: "set_kanji_meaning", READINGS: "set_kanji_readings"}


def still_blank(session: Session, char: str, name: str) -> bool:
    """그 한자의 그 칸이 아직 에이전트가 채울 빈칸인가. 내가 고친 한자의 뜻과, 설정을 끈 음훈은 채울 것이 아니다."""
    kanji = session.scalar(select(Kanji).where(Kanji.char == char))
    if kanji is None:
        return False
    if name == MEANING:
        return not kanji.edited and not (kanji.meaning or "").strip()
    if not get_settings().provisional_readings:
        return False
    return session.scalar(select(KanjiReading.id).where(KanjiReading.kanji_id == kanji.id).limit(1)) is None


def check(task: Task, output: Any) -> None:
    expect_keys(output, {"summary"}, "출력")
    expect(is_text(output["summary"]) and output["summary"].strip() != "", "summary가 비어 있다")
    session = object_session(task)
    if session is None:
        return
    called = set(session.scalars(
        select(ToolCall.tool).where(ToolCall.task_id == task.id, ToolCall.ok.is_(True)).distinct()
    ))
    char = (task.input or {}).get("kanji", "")
    for name in (task.input or {}).get("fill", []):
        tool = SETTERS.get(name)
        if tool is None or tool in called:
            continue
        expect(not still_blank(session, char, name), f"{char}의 {name}이 아직 비어 있다. {tool}을 부른 뒤에 답한다")


def apply(session: Session, task: Task, output: Any) -> None:
    """넣을 것이 없다. 보고는 큐가 작업의 `output`에 남긴다."""


HANDLERS[KIND] = Handler(check, apply)

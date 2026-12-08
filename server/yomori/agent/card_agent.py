"""v3 방식 B의 카드당 에이전트 `card_agent`의 검사와 넣기. 모양은 `specs/agent-prompts.md`에 있다.

에이전트는 결과를 쓰기 도구(`yomori/tools.py`)로 이미 올렸다. 마지막 답은 무엇을 했는지의 보고일 뿐이라 넣을 것이 없다.
"""
from typing import Any

from sqlalchemy.orm import Session

from yomori.agent.kinds import HANDLERS, Handler, expect, expect_keys, is_text
from yomori.models import Task

KIND = "card_agent"


def check(task: Task, output: Any) -> None:
    expect_keys(output, {"summary", "words_checked"}, "출력")
    expect(is_text(output["summary"]), "summary가 문자열이 아니다")
    count = output["words_checked"]
    expect(type(count) is int and count >= 0, "words_checked가 0 이상의 정수가 아니다")


def apply(session: Session, task: Task, output: Any) -> None:
    """넣을 것이 없다. 보고는 큐가 작업의 `output`에 남긴다."""


HANDLERS[KIND] = Handler(check, apply)

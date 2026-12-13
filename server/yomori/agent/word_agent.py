"""v3 방식 C의 단어 에이전트 `word_agent`의 검사와 넣기. 지시문은 `word_agent_prompt.py`에 있다.

에이전트는 결과를 쓰기 도구(`yomori/tools.py`)로 이미 올렸다. 마지막 답은 무엇을 했는지의 보고일 뿐이라 넣을 것이 없다.
다만 일을 하지 않고 끝냈다는 답은 받지 않는다. 마지막 답은 스스로 적은 보고라서, 도구 호출의 기록으로 본다.
- 묶음을 읽었는가(`read_words`). 단어의 id를 모르고는 아무것도 올릴 수 없다.
- 표현이 아닌 단어마다 도구로 보았는가: 그 단어를 사전에서 찾았거나(`lookup_word`) 그 단어의 id로 도구를 불렀다.
- 표현이 아닌 단어마다 예문이 셋이거나, 예문을 검사하거나 넣으려 한 적이 있는가(`check_example`, `add_example`).
  사전에 없는 단어처럼 예문을 끝내 넣지 못하는 단어가 있어서 넣은 수는 따지지 않는다.
표현은 따지지 않는다. 붙는 꼴과 노트의 예문은 `read_words`의 답만으로 판단하고, 틀린 데가 없으면 부를 도구가 없다.
사전에서 찾을 때도 〜를 뺀 표기로 찾아서 단어의 표기와 맞대어 볼 수 없다.
다시 시킨 작업은 앞선 시도의 호출도 센다. 이미 올린 것을 다시 올리게 하지 않는다.
"""
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, object_session

from yomori.agent.kinds import HANDLERS, Handler, expect, expect_keys, is_text
from yomori.importer.example import EXAMPLES_PER_WORD, examples_of, standing, word_hash
from yomori.importer.expressions import is_expression
from yomori.models import Task, ToolCall, Word, WordGloss

KIND = "word_agent"


def check(task: Task, output: Any) -> None:
    expect_keys(output, {"summary", "words_checked"}, "출력")
    expect(is_text(output["summary"]), "summary가 문자열이 아니다")
    count = output["words_checked"]
    expect(type(count) is int and count >= 0, "words_checked가 0 이상의 정수가 아니다")
    session = object_session(task)
    if session is None:
        return
    calls = list(session.scalars(select(ToolCall).where(ToolCall.task_id == task.id)))
    expect(
        any(call.tool == "read_words" and call.ok for call in calls),
        "묶음을 읽지 않았다. read_words를 부르고 단어를 본 뒤에 답한다",
    )
    named = [(call, call.arguments if isinstance(call.arguments, dict) else {}) for call in calls]
    looked_up = {arguments.get("surface") for call, arguments in named if call.ok and call.tool == "lookup_word"}
    by_id = {arguments.get("word_id") for call, arguments in named if call.ok}
    tried_examples = {
        arguments.get("word_id") for call, arguments in named if call.tool in ("check_example", "add_example")
    }
    words = [session.get(Word, word_id) for word_id in (task.target or {}).get("word", [])]
    words = [word for word in words if word is not None]
    current = examples_of(session, [word.id for word in words])
    for word in words:
        if is_expression(word):
            continue
        expect(
            word.surface in looked_up or word.id in by_id,
            f"{word.surface}(id {word.id})를 도구로 보지 않았다. lookup_word로 사전과 대조한 뒤에 답한다",
        )
        glosses = list(session.scalars(
            select(WordGloss.gloss).where(WordGloss.word_id == word.id).order_by(WordGloss.position, WordGloss.id)
        ))
        kept, _ = standing(current.get(word.id, []), word_hash(word.surface, word.reading, glosses))
        expect(
            len(kept) >= EXAMPLES_PER_WORD or word.id in tried_examples,
            f"{word.surface}(id {word.id})의 예문이 {len(kept)}개다. check_example로 검사해 add_example로 넣은 뒤에 답한다",
        )


def apply(session: Session, task: Task, output: Any) -> None:
    """넣을 것이 없다. 보고는 큐가 작업의 `output`에 남긴다."""


HANDLERS[KIND] = Handler(check, apply)

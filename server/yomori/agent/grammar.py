"""문법 노트 검사 `check_grammar`의 모양 검사와 결과 넣기. 지시문은 `grammar_prompt.py`에 있다.

입력과 출력의 모양은 `specs/agent-prompts.md`의 `check_grammar`에 있다.
`kinds.py`가 이 파일을 불러오면 `HANDLERS`에 스스로 등록한다.
"""
from typing import Any

from sqlalchemy.orm import Session

from yomori import review
from yomori.agent.kinds import HANDLERS, Handler, expect, expect_keys, expect_list, is_text
from yomori.importer.grammar import CHECK_KIND
from yomori.importer.grammar_detail import enqueue_details
from yomori.importer.grammar_example import enqueue_grammar_examples
from yomori.importer.grammar_parse import TILDES
from yomori.models import GrammarItem, GrammarNote, Task

FIELDS = {"pattern": "문형", "meaning": "뜻", "line": "줄"}
# 노트 전체를 가리키는 ref
NOTE_REF = 0


def check(task: Task, output: Any) -> None:
    expect_keys(output, {"suspects"}, "출력")
    expect_list(output["suspects"], "suspects")
    count = len(task.input["items"])
    for index, suspect in enumerate(output["suspects"], 1):
        where = f"suspects의 {index}번째"
        # 줄의 후보는 고칠 값이 없다. suggestion을 빼거나 null로 적어도 받는다.
        if isinstance(suspect, dict) and suspect.get("field") == "line" and suspect.get("suggestion") is None:
            suspect["suggestion"] = ""
        expect_keys(suspect, {"ref", "field", "reason", "suggestion"}, where)
        ref = suspect["ref"]
        expect(type(ref) is int and NOTE_REF <= ref <= count, f"{where}: ref가 입력에 없다")
        expect(is_text(suspect["field"]) and suspect["field"] in FIELDS, f"{where}: field는 {', '.join(FIELDS)} 가운데 하나다")
        expect(ref != NOTE_REF or suspect["field"] == "line", f"{where}: ref가 0이면 field는 line이다")
        expect(is_text(suspect["reason"]) and suspect["reason"].strip() != "", f"{where}: reason이 비어 있다")
        expect(is_text(suspect["suggestion"]), f"{where}: suggestion이 글이 아니다")
        expect(
            suspect["field"] == "line" or "\n" not in suspect["suggestion"].strip(),
            f"{where}: suggestion이 한 줄이 아니다",
        )


def apply(session: Session, task: Task, output: Any) -> None:
    target = task.target or {}
    note = session.get(GrammarNote, target["grammar_note"][0])
    if note is None:
        return
    items = [session.get(GrammarItem, item_id) for item_id in target["grammar_item"]]
    for suspect in output["suspects"]:
        field, reason = FIELDS[suspect["field"]], suspect["reason"].strip()
        if suspect["ref"] == NOTE_REF:
            review.suspect(session, note, field, reason, found_by="에이전트", note=f"{field}: {reason}")
            continue
        item, row = items[suspect["ref"] - 1], task.input["items"][suspect["ref"] - 1]
        # 받아 간 사이에 지워졌거나 문형이나 뜻이 바뀐 줄의 답은 옛 값을 본 것이다. 넣지 않는다.
        if item is None or (item.pattern, item.meaning) != (row["pattern"], row["meaning"]):
            continue
        # 줄의 후보는 고칠 값이 없다. 어떻게 고칠지는 이유에 있다.
        suggestion = "" if field == "줄" else suspect["suggestion"].strip()
        if field == "문형":
            suggestion = suggestion.translate(TILDES)
        if suggestion and suggestion == review.current_value(session, item, field):
            continue
        note_text = f"{field}: {reason}" + (f" (제안: {suggestion})" if suggestion else "")
        review.suspect(session, item, field, reason, found_by="에이전트", suggestion=suggestion, note=note_text)
    # 검사가 끝난 노트의 문형에 한자 표기를 묻는다(39). 이 작업은 아직 "진행 중"이다.
    enqueue_details(session, run_id=task.run_id, skip_task=task.id)
    # 한자 표기를 이미 받은 문형(뜻만 바뀐 것)에는 예문을 쓴다(40). 열린 후보가 생겼으면 올리지 않는다.
    enqueue_grammar_examples(session, run_id=task.run_id, skip_task=task.id)


def failed(session: Session, task: Task) -> None:
    """세 번 모두 답을 받지 못했다. 그 문형은 검사를 받지 않은 것이므로 다음 넣기가 다시 올리게 지문을 지운다.

    받아 간 뒤에 값이 바뀐 문형(내가 승인해 고친 것)은 건드리지 않는다. 그 지문은 이 작업이 적은 것이 아니다.
    """
    for item_id, row in zip((task.target or {}).get("grammar_item", []), task.input["items"]):
        item = session.get(GrammarItem, item_id)
        if item is not None and (item.pattern, item.meaning) == (row["pattern"], row["meaning"]):
            item.checked_hash = None
    session.flush()
    # 다른 묶음의 검사가 끝나 있으면 그 문형들의 한자 표기를 묻는다. 지문을 지운 문형은 묻지 않는다.
    enqueue_details(session, run_id=task.run_id)
    enqueue_grammar_examples(session, run_id=task.run_id)


HANDLERS[CHECK_KIND] = Handler(check, apply, failed=failed)

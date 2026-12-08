"""문형의 한자 표기와 후리가나 `grammar_detail`의 모양 검사와 결과 넣기(39). 지시문은 `grammar_detail_prompt.py`에 있다.

입력과 출력의 모양은 `specs/agent-prompts.md`의 `grammar_detail`에 있다. 사전 확인은 `importer/grammar_detail.py`의 `judge`다.
답의 모양(키, ref)이 틀리면 묶음을 다시 시킨다. 사전 확인에 어긋난 표기 하나는 그것만 넣지 않는다.
`kinds.py`가 이 파일을 불러오면 `HANDLERS`에 스스로 등록한다.
"""
import logging
from typing import Any

from sqlalchemy.orm import Session

from yomori.agent.kinds import HANDLERS, Handler, expect, expect_keys, expect_list, is_ref, is_text
from yomori.config import get_settings
from yomori.importer.grammar_detail import FURIGANA_KEYS, KANJI_KEYS, KIND, judge, pattern_hash
from yomori.importer.grammar_example import enqueue_grammar_examples
from yomori.jmdict.lookup import open_dictionary
from yomori.models import GrammarItem, Task

log = logging.getLogger(__name__)


def check(task: Task, output: Any) -> None:
    expect_keys(output, {"items"}, "출력")
    expect_list(output["items"], "items")
    count = len(task.input["items"])
    seen: set[int] = set()
    for index, answer in enumerate(output["items"], 1):
        where = f"items의 {index}번째"
        expect_keys(answer, {"ref", "kanji", "furigana"}, where)
        expect(is_ref(answer["ref"], count), f"{where}: ref가 입력에 없다")
        expect(answer["ref"] not in seen, f"{where}: ref {answer['ref']}이 두 번 나온다")
        seen.add(answer["ref"])
        for name, keys in (("kanji", KANJI_KEYS), ("furigana", FURIGANA_KEYS)):
            expect_list(answer[name], f"{where}의 {name}")
            for number, entry in enumerate(answer[name], 1):
                expect_keys(entry, set(keys), f"{where}의 {name} {number}번째")
                expect(all(is_text(entry[key]) for key in keys), f"{where}의 {name} {number}번째: 글이 아닌 값이 있다")
    expect(len(seen) == count, "items: 입력의 문형이 모두 있지 않다")


def apply(session: Session, task: Task, output: Any) -> None:
    item_ids = (task.target or {}).get("grammar_item", [])
    rows = task.input["items"]
    with open_dictionary(get_settings().dictionary_path) as connection:
        for answer in output["items"]:
            item, row = session.get(GrammarItem, item_ids[answer["ref"] - 1]), rows[answer["ref"] - 1]
            # 받아 간 사이에 지워졌거나 문형이 바뀐 줄의 답은 옛 문형을 본 것이다. 다음 넣기가 다시 묻는다.
            if item is None or item.pattern != row["pattern"]:
                continue
            forms, furigana, reasons = judge(item.pattern, answer, connection)
            for reason in reasons:
                log.info("한자 표기를 넣지 않았다. 작업 %s, %s: %s", task.id, item.pattern, reason)
            item.kanji_forms, item.furigana, item.detail_hash = forms, furigana, pattern_hash(item.pattern)
    session.flush()
    # 한자 표기를 받은 문형에 예문을 쓴다(40). 노트에 열린 후보가 있으면 올리지 않는다.
    enqueue_grammar_examples(session, run_id=task.run_id)


HANDLERS[KIND] = Handler(check, apply)

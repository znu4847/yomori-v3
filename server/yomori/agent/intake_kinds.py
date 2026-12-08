"""화면 입력의 두 종류(write_gloss, verify_word)의 검사와 넣기. `agent/kinds.py`의 `HANDLERS`에 등록되어 있다.

모양은 `specs/agent-prompts.md`에 있다. 단계를 넘기는 일은 여기서 하지 않는다. 작업이 끝나면 큐가
`intake/steps.py`의 `task_settled`를 부른다.
"""
from typing import Any

from sqlalchemy.orm import Session

from yomori.importer.readings import hiragana, kana_only
from yomori.intake import steps
from yomori.models import Intake, Task, Word

GLOSS_UNSURE = "뜻을 에이전트가 확신하지 못했다"
VERIFIED = "사전에 없어 웹에서 확인함"
NOT_FOUND = "웹에서도 확인하지 못해 넣지 않았다"
NO_EVIDENCE = "웹에서 근거를 찾지 못해 넣지 않았다"
VERIFY_KEYS = {"exists", "reading", "pos", "glosses", "evidence", "reason"}


def check_glosses(glosses: Any) -> None:
    # 넣을 수 없는 것만 돌려보낸다. 넷을 넘는 뜻, 맞춤 꼴이 같은 뜻((값이) 오르다, 오르다)은
    # 넣을 때 추린다(`steps.add_glosses`). 그런 것으로 다시 시키면 토큰만 든다.
    kinds.expect_list(glosses, "glosses")
    kinds.expect(glosses != [], "glosses가 비어 있다")
    kinds.expect(all(kinds.is_text(gloss) and gloss.strip() != "" for gloss in glosses), "glosses에 빈 뜻이 있다")


# write_gloss

def check_write_gloss(task: Task, output: Any) -> None:
    kinds.expect_keys(output, {"glosses", "unsure"}, "출력")
    check_glosses(output["glosses"])
    kinds.expect(isinstance(output["unsure"], bool), "unsure가 참거짓이 아니다")


def apply_write_gloss(session: Session, task: Task, output: Any) -> None:
    word, = kinds.target_words(session, task) or [None]
    # 그 사이에 지워진 단어, 노트에서 뜻이 들어온 단어에는 넣지 않는다.
    if word is None or steps.word_glosses(session, word):
        return
    steps.add_glosses(session, word, output["glosses"])
    if output["unsure"]:
        kinds.flag(word, GLOSS_UNSURE)


# verify_word

def evidence_urls(output: Any) -> list[str]:
    urls = (item["url"].strip() for item in output["evidence"])
    return list(dict.fromkeys(url for url in urls if url.startswith(("http://", "https://"))))


def check_verify_word(task: Task, output: Any) -> None:
    kinds.expect_keys(output, VERIFY_KEYS, "출력")
    kinds.expect(isinstance(output["exists"], bool), "exists가 참거짓이 아니다")
    for key in ("reading", "pos", "reason"):
        kinds.expect(kinds.is_text(output[key]), f"{key}가 글이 아니다")
    kinds.expect_list(output["glosses"], "glosses")
    kinds.expect(all(kinds.is_text(gloss) for gloss in output["glosses"]), "glosses에 글이 아닌 것이 있다")
    kinds.expect_list(output["evidence"], "evidence")
    for index, item in enumerate(output["evidence"], 1):
        where = f"evidence의 {index}번째"
        kinds.expect_keys(item, {"url", "quote"}, where)
        kinds.expect(kinds.is_text(item["url"]) and kinds.is_text(item["quote"]), f"{where}: url과 quote는 글이다")
    # 저장할 답이면 저장할 수 있는 값이어야 한다.
    if output["exists"] and evidence_urls(output):
        kinds.expect(kana_only(output["reading"].strip()), "reading은 가나로만 적는다")
        check_glosses(output["glosses"])


def apply_verify_word(session: Session, task: Task, output: Any) -> None:
    intake = session.get(Intake, task.intake_id) if task.intake_id is not None else None
    # 그 사이에 줄이 지워졌거나 이미 처리된 것이다.
    if intake is None or intake.status not in steps.ACTIVE or intake.word_id is not None:
        return
    urls = evidence_urls(output)
    if not output["exists"]:
        steps.refuse(intake, " ".join(output["reason"].split()) or NOT_FOUND)
        return
    if not urls:
        steps.refuse(intake, NO_EVIDENCE)
        return
    reading = output["reading"].strip()
    if hiragana(reading) in steps.find_words(session, intake.surface):
        steps.refuse(intake, f"이미 단어장에 있는 단어다: {intake.surface} {reading}")
        return

    word = Word(
        surface=intake.surface, reading=reading, source="화면 입력",
        pos=" ".join(output["pos"].split()) or None, agent_done=False,
    )
    session.add(word)
    kinds.flag(word, f"{VERIFIED}: {', '.join(urls)}")
    steps.add_glosses(session, word, output["glosses"])
    steps.attach_categories(session, word, intake.categories or [])
    # 뜻은 이 확인이 썼다. 첫 단계를 지난 것으로 두면 큐가 한자 연결부터 이어 간다.
    intake.word, intake.reading, intake.step = word, reading, "뜻 쓰기"
    session.flush()
    task.target = {"word": [word.id]}


# 맨 아래에서 부른다. `kinds`가 이 파일의 함수를 `HANDLERS`에 등록하므로 둘이 서로를 부른다.
# 위의 함수들은 불릴 때에만 `kinds`의 도구를 쓴다.
from yomori.agent import kinds  # noqa: E402

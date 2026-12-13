"""v3 방식 B: 카드 한 장을 에이전트 하나(`card_agent`)가 맡는다."""

from datetime import datetime, timezone

import pytest
from sqlalchemy import select

from helpers import end_kanji_agents
from test_import_run import notes, write  # noqa: F401  (fixture)
from yomori.agent import queue
from yomori.agent.kinds import HANDLERS, OutputError
from yomori.agent.prompts import build_prompt, toolset
from yomori.config import get_settings
from yomori.importer.run import run_import
from yomori.importer.tasks import HOLDING_TASKS
from yomori.models import Category, Kanji, Task, Word, WordKanji

MING = "## 明 밝을 명\n0001\n### 음독\n説明 せつめい 설명\n### 훈독\n明かり あかり 불빛\n### 음\nめい\n### 훈\n明かり あかり\n"
AN = "## 案 책상 안\n0002\n### 음독\n案内 あんない 안내\n### 음\nあん\n"
NOW = datetime(2026, 12, 8, 12, tzinfo=timezone.utc)


def card_words(session, char):
    return sorted(session.scalars(
        select(WordKanji.word_id).join(Kanji).where(Kanji.char == char, WordKanji.card_order.is_not(None))
    ))


def test_mode_b_queues_one_card_agent_per_card(session, notes):
    write(notes, "0001.md", MING)
    write(notes, "0002.md", AN)
    run = run_import(session, get_settings(), mode="B")
    tasks = session.scalars(select(Task).where(Task.kind == "card_agent").order_by(Task.id)).all()
    assert [task.input for task in tasks] == [
        {"task_id": tasks[0].id, "kanji": "明"}, {"task_id": tasks[1].id, "kanji": "案"},
    ]
    assert [sorted(task.target["word"]) for task in tasks] == [card_words(session, "明"), card_words(session, "案")]
    assert [task.target["kanji"] for task in tasks] == [["明"], ["案"]]
    assert all(task.mode == "B" and task.prompt_version == "B-2" and task.run_id == run.id for task in tasks)
    assert run.report["tasks"]["card_agent"] == 2
    # 카드의 단어는 에이전트가 끝낼 때까지 처리 중이다.
    assert not any(word.agent_done for word in session.scalars(select(Word)))
    # 작업꾼은 그 작업을 B의 도구 모음으로 부르고, 지시문에는 작업 번호와 한자가 실린다.
    assert toolset("card_agent") == "yomori-b"
    prompt = build_prompt("card_agent", tasks[0].input)
    assert prompt.endswith(f'{{"task_id":{tasks[0].id},"kanji":"明"}}') and "read_card" in prompt


def test_mode_b_queues_no_check_words_relate_example(session, notes):
    write(notes, "0001.md", MING)
    write(notes, "0002.md", AN)
    run_import(session, get_settings(), mode="v2")
    v2 = {task.kind for task in session.scalars(select(Task))}
    assert {"check_words", "example"} <= v2 and "card_agent" not in v2

    write(notes, "0001.md", MING.replace("불빛", "등불"))
    write(notes, "0002.md", AN.replace("안내", "안내하다"))
    run = run_import(session, get_settings(), mode="B")
    kinds = {task.kind for task in session.scalars(select(Task).where(Task.run_id == run.id))}
    assert "card_agent" in kinds
    assert kinds.isdisjoint({"check_words", "reading_type", "relate", "example"})
    # 앞의 v2 넣기가 올려 두고 아직 대기 중인 같은 카드의 check_words는 B의 작업으로 바뀐다.
    assert session.scalars(select(Task).where(Task.kind == "check_words", Task.status == "대기")).all() == []


def test_card_agent_output_shape_checked(session, notes):
    write(notes, "0001.md", MING)
    run_import(session, get_settings(), mode="B")
    task = session.scalars(select(Task).where(Task.kind == "card_agent")).one()
    check = HANDLERS["card_agent"].check
    check(task, {"summary": "단어 셋을 보고 예문 둘을 넣었다", "words_checked": 3})
    for bad in (
        [], {"summary": "끝"}, {"summary": "끝", "words_checked": 1, "extra": 1},
        {"summary": 1, "words_checked": 1}, {"summary": "끝", "words_checked": "3"},
        {"summary": "끝", "words_checked": True}, {"summary": "끝", "words_checked": -1},
    ):
        with pytest.raises(OutputError):
            check(task, bad)

    settings = get_settings()
    end_kanji_agents(session)
    claimed = queue.claim(session, settings, NOW, ["card_agent"])
    assert claimed["task"]["id"] == task.id
    outcome = queue.result(session, task.id, {"summary": "끝", "words_checked": "3"}, 10, NOW)
    assert outcome.status == 400 and session.get(Task, task.id).status == "대기"
    queue.claim(session, settings, NOW, ["card_agent"])
    outcome = queue.result(session, task.id, {"summary": "끝", "words_checked": 3}, 10, NOW)
    assert outcome.status == 200
    session.refresh(task)
    assert task.status == "끝남" and task.output == {"summary": "끝", "words_checked": 3}
    assert all(word.agent_done for word in session.scalars(select(Word)))


def test_mode_b_followup_has_no_relate(session, notes):
    write(notes, "0001.md", MING)
    write(notes, "0002.md", AN)
    run = run_import(session, get_settings(), mode="B")
    kinds = {task.kind for task in session.scalars(select(Task).where(Task.run_id == run.id))}
    # 뜻이 빈 한자(説, 内)는 B에서 `kanji_meaning`이 아니라 한자마다 `kanji_agent`가 맡는다.
    assert {"card_agent", "kanji_agent"} <= kinds and kinds.isdisjoint({"relate", "kanji_meaning"})
    # 뒤의 파이프라인이 에이전트를 기다리는지 보려고 같은 넣기에 다른 종류의 작업을 하나 둔다.
    session.add(Task(kind="kanji_meaning", input={"kanji": []}, target={"kanji": []}, origin="넣기", run=run, mode="B"))
    session.commit()

    # 한자 에이전트가 먼저 돌고, 카드의 에이전트가 모두 끝나야 뒤의 파이프라인이 돈다.
    settings = get_settings()
    assert queue.claim(session, settings, NOW, ["kanji_meaning"])["task"] is None
    assert queue.claim(session, settings, NOW, ["card_agent"])["task"] is None
    end_kanji_agents(session)
    first = queue.claim(session, settings, NOW)["task"]
    assert first["kind"] == "card_agent"
    assert queue.result(session, first["id"], {"summary": "끝", "words_checked": 2}, 10, NOW).status == 200
    second = queue.claim(session, settings, NOW)["task"]
    assert second["kind"] == "card_agent"
    assert queue.result(session, second["id"], {"summary": "끝", "words_checked": 1}, 10, NOW).status == 200
    assert queue.claim(session, settings, NOW, ["kanji_meaning"])["task"]["kind"] == "kanji_meaning"
    # 끝난 뒤에도 B 넣기에는 관련어와 예문이 올라가지 않는다.
    assert session.scalars(select(Task).where(Task.kind.in_(("relate", "example")))).all() == []


def holding_words(session):
    return {word_id for target in session.scalars(select(Task.target).where(*HOLDING_TASKS))
            for word_id in (target or {}).get("word", [])}


def test_mode_b_frees_word_that_left_the_card(session, notes):
    # v2가 두 카드를 한 check_words에 묶어 두었다. 그 사이에 카드에서 지운 단어는 처리 중으로 남지 않는다.
    write(notes, "0001.md", MING)
    write(notes, "0002.md", AN)
    run_import(session, get_settings(), mode="v2")
    gone = session.scalars(select(Word).where(Word.surface == "明かり")).one()
    write(notes, "0001.md", MING.replace("明かり あかり 불빛\n", "").replace("설명", "해설"))
    run_import(session, get_settings(), mode="B")
    session.expire_all()
    agent, = session.scalars(select(Task).where(Task.kind == "card_agent")).all()
    assert gone.id not in agent.target["word"] and gone.id not in holding_words(session)
    assert gone.agent_done is True


def test_mode_b_refreshes_waiting_relate(session, notes):
    # 앞의 v2 넣기가 올려 둔 relate는 B 넣기에서도 지금의 노트에 맞춘다.
    card = "## 案 생각 안\n0002\n### 음독\n勘案 かんあん 감안, 고려\n### 음\nあん\n\n" \
           "## 考 생각할 고\n0003\n### 음독\n考慮 こうりょ 고려\n### 음\nこう\n"
    write(notes, "0002.md", card)
    run_import(session, get_settings(), mode="v2")
    weigh = session.scalars(select(Word).where(Word.surface == "勘案")).one()
    waiting = session.scalars(select(Task).where(Task.kind == "relate", Task.status == "대기")).all()
    assert any(candidate["id"] == weigh.id for task in waiting for row in task.input["words"]
               for candidate in row["candidates"])
    write(notes, "0002.md", card.replace("감안, 고려", "감안, 고려, 참작"))
    run_import(session, get_settings(), mode="B")
    session.expire_all()
    seen = 0
    for task in session.scalars(select(Task).where(Task.kind == "relate", Task.status == "대기")):
        assert weigh.id not in task.target["word"]
        for row in task.input["words"]:
            for candidate in row["candidates"]:
                if candidate["id"] == weigh.id:
                    assert candidate["glosses"] == ["감안", "고려", "참작"]
                    seen += 1
    assert seen

"""v3 방식 C: 형식에 따라 길이 갈린다. 한자 카드는 `card_agent`, 어휘와 표현은 한자마다 `kanji_agent`, 단어 묶음마다 `word_agent`.

도구가 실제로 단어장을 바꾸는지, 뜻 반영 규칙을 서버가 지키게 하는지, 누가 무엇을 부를 수 있는지, 순서와 상한을 본다.
"""

from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text

from alembic import command
from helpers import BACKEND_OPTIONS
from test_import_run import notes, write  # noqa: F401  (fixture)
from test_kanji_readings import table  # noqa: F401  (fixture)
from yomori import import_queue, review, routes, trace
from yomori.agent import kanji_agent_prompt, queue, word_agent_prompt
from yomori.agent.prompts import build_prompt, toolset
from yomori.config import get_settings
from yomori.importer.run import run_import
from yomori.main import create_app
from yomori.models import Example, Fix, Kanji, KanjiReading, Task, ToolCall, Word, WordKanji, WordRelation
from yomori.tools import call_limit

NOW = datetime(2026, 12, 14, 12, tzinfo=timezone.utc)
VOCAB = (
    "勘案 かんあん 감안\n学校 がっこう 학교\n袋叩き ふくろだたき 몰매\n峠 とうげ 고개\n"
    "出発 しゅっぱつ 출발\n日々 ひび 나날\n明日 あした 내일\n"
)
EXPRESSION = (
    "## 〜ざるを得ない\n읽기: ざるをえない\n뜻: ~하지 않을 수 없다\n붙는 꼴: 동사 ない형\n"
    "예문: 行くざるを得ない。 / 가지 않을 수 없다.\n예문: 認めざるを得ない。 / 인정하지 않을 수 없다.\n"
)


def tasks(session, kind, run=None):
    query = select(Task).where(Task.kind == kind).order_by(Task.id)
    if run is not None:
        query = query.where(Task.run_id == run.id)
    return list(session.scalars(query))


def kanji_of(session, char):
    session.expire_all()
    return session.scalar(select(Kanji).where(Kanji.char == char))


def readings_of(session, char):
    session.expire_all()
    return sorted(
        (row.kind, row.reading, row.surface, row.written_by)
        for row in session.scalars(select(KanjiReading).join(Kanji).where(Kanji.char == char))
    )


def fixes_of(session, target):
    session.expire_all()
    return review.fixes_of(session, target)


def call(client, name, task, **arguments):
    return client.post(f"/api/tools/{name}", json={"task_id": task.id, **arguments})


def start(session, task):
    task.status, task.claimed_at = "진행 중", None
    session.commit()
    return task


@pytest.fixture
def vocab(session, notes):
    write(notes, "어휘/시험.md", VOCAB)
    return run_import(session, get_settings(), mode="C")


@pytest.fixture
def client(session, notes):
    with TestClient(create_app(run_queue=False), backend_options=BACKEND_OPTIONS) as client:
        yield client


def kanji_task(session, run, char):
    return next(task for task in tasks(session, "kanji_agent", run) if task.input["kanji"] == char)


# 길: 방식과 형식에서 워크플로로 가는 정해진 표

CARD = "## 明 밝을 명\n0001\n### 음독\n説明 せつめい 설명\n### 음\nめい\n"
TWO_WORDS = "峠 とうげ 고개\n出発 しゅっぱつ 출발\n"


def kinds_of(session, run):
    return {task.kind for task in session.scalars(select(Task).where(Task.run_id == run.id))}


def test_route_table():
    # 형식 → 워크플로. 에이전트를 고른 넣기(요청의 agent)는 형식이 정해지면 그 워크플로가 된다
    assert [routes.resolve("agent", format) for format in ("kanji_card", "vocab", "expression")] == ["B", "C", "C"]
    assert [routes.resolve(mode, "vocab") for mode in ("v2", "A", "B", "C")] == ["v2", "A", "B", "C"]
    assert routes.agents_for("B", "kanji_card") == ("card_agent",)
    assert routes.agents_for("C", "vocab") == routes.agents_for("C", "expression") == ("kanji_agent", "word_agent")
    # 표에 없는 짝은 에이전트가 맡지 않는다. B는 카드 전용, C는 단어 노트 전용이다
    assert routes.agents_for("B", "vocab") == routes.agents_for("B", "expression") == ()
    assert routes.agents_for("C", "kanji_card") == ()
    assert all(routes.agents_for(mode, format) == () for mode in ("v2", "A", None)
               for format in ("kanji_card", "vocab", "expression"))
    # 형식 하나로 넣을 때: B는 한자 카드만, C는 어휘와 표현만, v2와 A는 모든 형식
    assert [routes.allowed("B", format) for format in ("kanji_card", "vocab", "expression")] == [True, False, False]
    assert [routes.allowed("C", format) for format in ("kanji_card", "vocab", "expression")] == [False, True, True]
    assert all(routes.allowed(mode, format) for mode in ("v2", "A") for format in ("kanji_card", "vocab", "expression"))
    # 정해진 워크플로는 늘 그 형식을 받는다. "C를 골랐는데 B로 갔다"는 기록은 없다
    assert all(routes.allowed(routes.resolve("agent", format), format) for format in ("kanji_card", "vocab", "expression"))


def test_card_arriving_in_c_takes_the_v2_path(session, notes):
    # C는 단어 노트 전용이다. 형식이 섞인 넣기(노트 폴더, 실험실)에 카드가 섞여 오면 그 카드는 표에 없어 v2의 길로 간다.
    # card_agent로 넘기지 않고, 카드의 단어에 딸려 온 미등록 한자(説)도 한자 에이전트가 아니라 kanji_meaning이 묻는다
    write(notes, "0001.md", CARD)
    run = run_import(session, get_settings(), mode="C")
    kinds = kinds_of(session, run)
    assert {"check_words", "kanji_meaning", "example"} <= kinds
    assert kinds.isdisjoint({"card_agent", "kanji_agent", "word_agent"})
    assert [task.target for task in tasks(session, "kanji_meaning", run)] == [{"kanji": ["説"]}]


def test_card_in_b_is_as_before(session, notes):
    # B는 그대로다. 같은 카드를 B로 넣으면 説의 뜻은 지금처럼 kanji_meaning이 묻는다
    write(notes, "0001.md", CARD)
    run = run_import(session, get_settings(), mode="B")
    kinds = kinds_of(session, run)
    assert {"card_agent", "kanji_meaning"} <= kinds and kinds.isdisjoint({"kanji_agent", "word_agent", "relate", "example"})
    assert "relate" not in run.report["tasks"] and "example" not in run.report["tasks"]


def test_mixed_notes_in_c_follow_the_table_item_by_item(session, notes):
    # 노트 폴더처럼 형식이 섞인 넣기는 항목의 종류마다 같은 표를 따른다. C에서 어휘는 에이전트가, 카드는 v2의 작업이 맡는다
    write(notes, "0001.md", CARD)
    write(notes, "어휘/시험.md", TWO_WORDS)
    run = run_import(session, get_settings(), mode="C")
    assert {"kanji_agent", "word_agent", "check_words", "kanji_meaning"} <= kinds_of(session, run)
    assert "card_agent" not in kinds_of(session, run)
    # 한자 에이전트는 어휘의 단어에 든 한자만 맡는다. 카드의 단어에 든 説은 kanji_meaning이 묻는다
    assert [task.input["kanji"] for task in tasks(session, "kanji_agent", run)] == list("峠出発")
    assert [task.target for task in tasks(session, "kanji_meaning", run)] == [{"kanji": ["説"]}]
    surfaces = dict(session.execute(select(Word.id, Word.surface)).all())
    assert [[surfaces[word_id] for word_id in task.target["word"]] for task in tasks(session, "word_agent", run)] == [
        ["峠", "出発"],
    ]
    assert [[surfaces[word_id] for word_id in task.target["word"]] for task in tasks(session, "check_words", run)] == [
        ["説明"],
    ]
    # 카드의 단어도 v2의 길을 끝까지 간다(예문). 에이전트가 맡은 단어에는 올리지 않는다
    assert [[surfaces[word_id] for word_id in task.target["word"]] for task in tasks(session, "example", run)] == [
        ["説明"],
    ]


def test_vocab_arriving_in_b_takes_the_whole_v2_path(session, notes):
    # B는 한자 카드 전용이다. 다른 길(노트 폴더, 실험실)로 어휘가 B에 섞여 오면 그 단어는 v2의 길로 간다.
    # 검사만 하고 관련어와 예문이 빠지던 구멍을 막는다
    write(notes, "0001.md", CARD)
    write(notes, "어휘/시험.md", "峠 とうげ 고개\n坂 さか 고개\n")
    run = run_import(session, get_settings(), mode="B")
    kinds = kinds_of(session, run)
    assert {"card_agent", "check_words", "relate", "example"} <= kinds
    assert kinds.isdisjoint({"kanji_agent", "word_agent"})
    assert (run.report["tasks"]["relate"], run.report["tasks"]["example"]) == (1, 1)
    words = {word.surface: word.id for word in session.scalars(select(Word))}
    vocab_ids = [words["峠"], words["坂"]]
    assert [task.target["word"] for task in tasks(session, "check_words", run)] == [vocab_ids]
    assert [task.target["word"] for task in tasks(session, "example", run)] == [vocab_ids]
    # 뜻이 같은 두 단어 가운데 뒤에 들어온 것이 관련어를 묻는다. 카드의 단어는 거기 들지 않는다
    assert [task.target["word"] for task in tasks(session, "relate", run)] == [[words["坂"]]]
    # 카드의 단어는 카드의 에이전트만 본다
    assert [task.target["word"] for task in tasks(session, "card_agent", run)] == [[words["説明"]]]
    # 바뀐 것 없이 다시 넣으면 더 올리지 않는다
    again = run_import(session, get_settings(), mode="B")
    assert kinds_of(session, again) == set()


def test_card_import_in_b_leaves_older_vocab_alone(session, notes):
    # 전부터 단어장에 있던 어휘(예문이 아직 없고, 관련어를 물은 적도 없다)는 B의 카드 넣기가 건드리지 않는다.
    # B의 넣기에 올라오는 것은 이번에 넣은 카드의 일뿐이다. 지난 실험의 숫자와 이어진다
    write(notes, "어휘/시험.md", "峠 とうげ 고개\n坂 さか 고개\n")
    first = run_import(session, get_settings(), mode="C")
    for task in session.scalars(select(Task).where(Task.run_id == first.id)):
        task.status = "끝남"
    session.commit()
    write(notes, "0001.md", CARD)
    run = run_import(session, get_settings(), mode="B")
    assert kinds_of(session, run) == {"card_agent", "kanji_meaning"}
    assert "relate" not in run.report["tasks"] and "example" not in run.report["tasks"]
    # v2로 넣은 어휘가 예문 없이 남아 있어도 같다
    for task in session.scalars(select(Task).where(Task.run_id == run.id)):
        task.status = "끝남"
    session.commit()
    write(notes, "어휘/둘.md", "明後日 あさって 모레\n")
    older = run_import(session, get_settings(), mode="v2")
    for task in session.scalars(select(Task).where(Task.run_id == older.id)):
        task.status = "끝남"
    session.commit()
    write(notes, "0002.md", "## 暗 어두울 암\n0002\n### 음독\n暗記 あんき 암기\n### 음\nあん\n")
    card_only = run_import(session, get_settings(), mode="B")
    assert kinds_of(session, card_only).isdisjoint({"relate", "example", "check_words", "word_agent", "kanji_agent"})
    assert "card_agent" in kinds_of(session, card_only)


def test_unchanged_notes_again_queue_nothing_for_the_pipeline(session, notes):
    # 에이전트가 맡는 단어에는 뒤따르는 파이프라인(관련어, 예문)을 올리지 않는다. 바뀐 것 없이 다시 넣어도 그렇다
    write(notes, "0001.md", CARD)
    first = run_import(session, get_settings(), mode="B")
    assert "card_agent" in kinds_of(session, first)
    assert kinds_of(session, run_import(session, get_settings(), mode="B")) == set()
    write(notes, "어휘/시험.md", TWO_WORDS)
    assert kinds_of(session, run_import(session, get_settings(), mode="C")) == {"kanji_agent", "word_agent"}
    again = run_import(session, get_settings(), mode="C")
    assert kinds_of(session, again) == set() and "relate" not in again.report["tasks"]


def test_workflow_tells_which_route_the_import_took(session, notes, vocab):
    # 노트 폴더의 넣기는 형식이 없다. 그 방식의 모든 줄을 따르고, 올린 작업의 수를 센다
    assert import_queue.workflow(session, vocab)["route"] == {"agents": [
        {"kind": "kanji_agent", "count": 11}, {"kind": "word_agent", "count": 2},
    ], "plain": ["kanji_card"]}
    # 형식이 하나로 정해진 넣기(화면)는 그 형식의 줄이다
    vocab.format = "vocab"
    session.commit()
    assert import_queue.workflow(session, vocab)["route"] == {"agents": [
        {"kind": "kanji_agent", "count": 11}, {"kind": "word_agent", "count": 2},
    ], "plain": []}
    # B의 섞인 넣기: 카드는 card_agent, 표에 없는 어휘와 표현은 v2의 작업으로 간다고 적는다
    write(notes, "0001.md", CARD)
    mixed = run_import(session, get_settings(), mode="B")
    assert import_queue.workflow(session, mixed)["route"] == {
        "agents": [{"kind": "card_agent", "count": 1}], "plain": ["vocab", "expression"],
    }
    # 에이전트가 맡지 않는 방식에는 길이 없다
    write(notes, "어휘/둘.md", "明後日 あさって 모레\n")
    assert import_queue.workflow(session, run_import(session, get_settings(), mode="v2"))["route"] is None


def test_route_has_no_counts_before_or_without_tasks(session, vocab):
    # 작업을 올리기 전(줄에서 기다림, 노트를 읽는 중)이거나 올리지 못하고 끝난 넣기에 0을 적지 않는다
    names = [{"kind": "kanji_agent", "count": None}, {"kind": "word_agent", "count": None}]
    vocab.format = "vocab"
    report = vocab.report
    for value in (None, {**report, "error": "시험"}, {**report, "ended": "시험"}):
        vocab.report = value
        session.commit()
        assert import_queue.route_of(session, vocab) == {"agents": names, "plain": []}
    vocab.report = report
    session.commit()
    assert [agent["count"] for agent in import_queue.route_of(session, vocab)["agents"]] == [11, 2]


def test_migration_adds_mode_c_and_downgrade_writes_it_as_b(database):
    config, engine = database
    insert = "INSERT INTO run (id, mode, started_at) VALUES (:id, :mode, '2026-12-14 00:00:00')"
    with engine.begin() as connection:
        connection.execute(text(insert), {"id": 1, "mode": "C"})
        connection.execute(text(
            "INSERT INTO task (kind, input, target, status, origin, run_id, mode, attempts, created_at) "
            "VALUES ('word_agent', '{}', '{}', '끝남', '넣기', 1, 'C', 0, '2026-12-14 00:00:00')"
        ))
    with pytest.raises(Exception):
        with engine.begin() as connection:
            connection.execute(text(insert), {"id": 2, "mode": "D"})
    command.downgrade(config, "0026")
    with engine.connect() as connection:
        assert connection.execute(text("SELECT mode FROM run")).scalars().all() == ["B"]
        assert connection.execute(text("SELECT mode, kind FROM task")).all() == [("B", "word_agent")]
    with pytest.raises(Exception):
        with engine.begin() as connection:
            connection.execute(text(insert), {"id": 2, "mode": "C"})
    command.upgrade(config, "head")
    with engine.begin() as connection:
        connection.execute(text(insert), {"id": 2, "mode": "C"})


# 넣기: 어떤 작업을 올리는가

def test_vocab_note_in_b_queues_kanji_agents_and_word_batches(session, vocab):
    kinds = {task.kind for task in session.scalars(select(Task).where(Task.run_id == vocab.id))}
    assert kinds == {"kanji_agent", "word_agent"}
    # 한자 에이전트: 노트의 단어에 든 한자 가운데 뜻이나 음훈이 빈 한자마다 하나
    agents = tasks(session, "kanji_agent", vocab)
    assert [task.input["kanji"] for task in agents] == list("勘案学校袋叩峠出発日明")
    assert all(task.input == {"task_id": task.id, "kanji": task.target["kanji"][0], "fill": task.input["fill"]}
               for task in agents)
    fills = {task.input["kanji"]: task.input["fill"] for task in agents}
    # 한자 사전에 후보가 있으면 음훈도 채운다. 사전에 없는 明은 뜻만이다.
    assert fills["叩"] == ["뜻", "음훈"] and fills["明"] == ["뜻"]
    # 단어 에이전트: 노트의 단어를 다섯씩 묶는다
    assert word_agent_prompt.BATCH == get_settings().word_agent_batch == 5
    batches = tasks(session, "word_agent", vocab)
    surfaces = dict(session.execute(select(Word.id, Word.surface)).all())
    assert [[surfaces[word_id] for word_id in task.target["word"]] for task in batches] == [
        ["勘案", "学校", "袋叩き", "峠", "出発"], ["日々", "明日"],
    ]
    assert [task.input for task in batches] == [{"task_id": task.id, "note": "시험"} for task in batches]
    assert all(task.mode == "C" for task in [*agents, *batches])
    assert {task.prompt_version for task in agents} == {"K-1"} and {task.prompt_version for task in batches} == {"W-2"}
    assert vocab.report["tasks"]["kanji_agent"] == 11 and vocab.report["tasks"]["word_agent"] == 2
    # 묶음의 단어는 에이전트가 끝낼 때까지 처리 중이고, 넣기는 끝나지 않았다
    assert not any(word.agent_done for word in session.scalars(select(Word))) and vocab.finished_at is None
    # 작업꾼은 둘 다 B와 같은 도구 모음으로 부르고, 지시문에는 작업 번호가 실린다
    assert toolset("kanji_agent") == toolset("word_agent") == "yomori-b"
    assert build_prompt("kanji_agent", agents[0].input).endswith(
        f'{{"task_id":{agents[0].id},"kanji":"勘","fill":["뜻","음훈"]}}')
    assert "read_words" in build_prompt("word_agent", batches[0].input)


def test_jouyou_readings_come_from_the_table_and_the_agent_fills_the_rest(session, notes, table):
    # 学은 상용한자다. 음훈은 상용한자표에서 코드가 바로 채우고 에이전트는 뜻만 맡는다. 叩은 표에 없어 에이전트가 고른다
    write(notes, "어휘/시험.md", "学校 がっこう 학교\n袋叩き ふくろだたき 몰매\n")
    run = run_import(session, get_settings(), mode="C")
    fills = {task.input["kanji"]: task.input["fill"] for task in tasks(session, "kanji_agent", run)}
    assert fills["学"] == ["뜻"] and fills["叩"] == ["뜻", "음훈"]
    assert readings_of(session, "学") == [("음", "がく", "", "사전"), ("훈", "まなぶ", "学ぶ", "사전")]
    assert readings_of(session, "叩") == []


def test_card_kanji_keeps_its_blank_readings(session, notes, table, client):
    # 카드가 있는 한자의 음훈은 카드가 정본이다. 카드에 음훈이 없어도 한자 에이전트가 상용한자표로 채우지 않는다(v2와 같다)
    write(notes, "0001.md", "## 学 배울 학\n0001\n### 음독\n学校 がっこう 학교\n")
    card_run = run_import(session, get_settings(), mode="B")
    write(notes, "어휘/시험.md", "見学 けんがく 견학\n")
    run = run_import(session, get_settings(), mode="C")
    assert kanji_of(session, "学").status == "등록" and readings_of(session, "学") == []
    # 뜻도 카드에 있으니 学에는 에이전트가 없다. 어휘의 단어에 든 한자 가운데 카드가 없는 見만 묻는다
    assert [task.input["kanji"] for task in tasks(session, "kanji_agent", run)] == ["見"]
    # 카드의 에이전트는 묶음과 한자의 도구를 부르지 못한다
    card = start(session, tasks(session, "card_agent", card_run)[0])
    assert call(client, "read_words", card).status_code == 403
    response = call(client, "set_kanji_meaning", card, char="校", meaning="학교 교", unsure=False, reason="시험")
    assert response.status_code == 403 and kanji_of(session, "校").meaning is None


def test_empty_readings_pick_is_not_asked_again(session, notes, vocab, client):
    settings = get_settings()
    agent = start(session, kanji_task(session, vocab, "叩"))
    assert call(client, "set_kanji_meaning", agent, char="叩", meaning="두드릴 고", unsure=False, reason="시험").json()["ok"]
    assert call(client, "set_kanji_readings", agent, char="叩", on=[], kun=[]).json()["result"] == {"added": 0}
    session.expire_all()
    assert queue.result(session, agent.id, {"summary": "고를 음훈이 없었다"}, 10, NOW).status == 200
    for task in tasks(session, "kanji_agent", vocab):
        task.status = "끝남"
    session.commit()
    # 고를 것이 없다고 답한 한자는 그 단어가 바뀌어 다시 넣어도 음훈을 다시 묻지 않는다
    write(notes, "어휘/시험.md", VOCAB.replace("몰매", "뭇매"))
    again = run_import(session, settings, mode="C")
    assert [task.input["kanji"] for task in tasks(session, "kanji_agent", again)] == ["袋"]
    assert readings_of(session, "叩") == []


def test_kanji_with_meaning_and_readings_gets_no_agent(session, notes, vocab):
    # 뜻과 음훈이 다 찬 한자는 다시 묻지 않는다. 묻고 있는 한자도 다시 올리지 않는다
    for task in tasks(session, "kanji_agent"):
        task.status = "끝남"
    kanji = kanji_of(session, "勘")
    kanji.meaning = "헤아릴 감"
    session.add(KanjiReading(kanji=kanji, kind="음", reading="かん", written_by="에이전트"))
    session.commit()
    write(notes, "어휘/시험.md", VOCAB + "勘 かん 감\n")
    again = run_import(session, get_settings(), mode="C")
    assert tasks(session, "kanji_agent", again) == []
    assert [len(task.target["word"]) for task in tasks(session, "word_agent", again)] == [1]


def test_edited_kanji_is_not_asked_for_its_meaning(session, notes):
    session.add(Kanji(char="峠", status="임시", meaning=None, edited=True))
    session.commit()
    write(notes, "어휘/시험.md", "峠 とうげ 고개\n")
    run = run_import(session, get_settings(), mode="C")
    assert [task.input["fill"] for task in tasks(session, "kanji_agent", run)] == [["음훈"]]


def test_expression_note_goes_to_word_agent(session, notes):
    write(notes, "표현/문형.md", EXPRESSION)
    run = run_import(session, get_settings(), mode="C")
    kinds = [task.kind for task in session.scalars(select(Task).where(Task.run_id == run.id).order_by(Task.id))]
    assert sorted(set(kinds)) == ["kanji_agent", "word_agent"]
    assert tasks(session, "word_agent", run)[0].input["note"] == "표현/문형"


def test_v2_still_uses_the_v2_pipeline(session, notes):
    write(notes, "어휘/시험.md", VOCAB)
    run = run_import(session, get_settings(), mode="v2")
    kinds = {task.kind for task in session.scalars(select(Task).where(Task.run_id == run.id))}
    assert {"check_words", "kanji_meaning"} <= kinds and kinds.isdisjoint({"kanji_agent", "word_agent"})


# 순서: 한자 에이전트 → 단어 에이전트 → 그 밖

def test_kanji_agents_run_before_word_agents_and_the_rest_after(session, vocab):
    settings = get_settings()
    session.add(Task(kind="merge_glosses", input={}, target={}, origin="넣기", run=vocab, mode="C"))
    session.commit()
    kanji_agents = tasks(session, "kanji_agent", vocab)
    assert queue.claim(session, settings, NOW, ["word_agent", "merge_glosses"])["task"] is None
    for index, task in enumerate(kanji_agents):
        claimed = queue.claim(session, settings, NOW)["task"]
        assert (claimed["kind"], claimed["id"]) == ("kanji_agent", task.id)
        # 한 자라도 돌고 있으면 단어 에이전트를 주지 않는다
        assert queue.claim(session, settings, NOW, ["word_agent"])["task"] is None
        if index == 0:
            # 실패로 굳은 한자 에이전트는 뒤를 막지 않는다
            queue.fail(session, task.id, "시험", 0, False, NOW)
        else:
            session.get(Task, task.id).status = "끝남"
            session.commit()
    first = queue.claim(session, settings, NOW)["task"]
    assert first["kind"] == "word_agent"
    assert queue.claim(session, settings, NOW, ["merge_glosses"])["task"] is None
    second = queue.claim(session, settings, NOW)["task"]
    assert second["kind"] == "word_agent"
    for claimed in (first, second):
        session.get(Task, claimed["id"]).status = "끝남"
    session.commit()
    assert queue.claim(session, settings, NOW)["task"]["kind"] == "merge_glosses"


# 한자 에이전트의 도구

def test_word_agents_wait_for_kanji_agents_of_an_earlier_import(session, notes, vocab):
    # 앞선 넣기가 묻고 있는 한자는 다음 넣기가 다시 올리지 않는다. 그 한자가 든 단어를 다음 넣기가 먼저 보지 않는다
    settings = get_settings()
    write(notes, "어휘/둘.md", "明後日 あさって 모레\n")
    second = run_import(session, settings, mode="C")
    assert [task.input["kanji"] for task in tasks(session, "kanji_agent", second)] == ["後"]
    for task in tasks(session, "kanji_agent", second):
        task.status = "끝남"
    session.commit()
    assert queue.claim(session, settings, NOW, ["word_agent"])["task"] is None
    for task in tasks(session, "kanji_agent", vocab):
        task.status = "끝남"
    session.commit()
    assert queue.claim(session, settings, NOW, ["word_agent"])["task"]["kind"] == "word_agent"


def test_lookup_kanji_gives_candidates_only_to_the_kanji_agent(session, vocab, client):
    agent = start(session, kanji_task(session, vocab, "叩"))
    result = call(client, "lookup_kanji", agent, char="叩").json()["result"]
    assert result["candidates"]["on"] == ["こう"]
    assert {"surface": "叩く", "reading": "たたく"} in result["candidates"]["kun"]
    other = start(session, tasks(session, "word_agent", vocab)[0])
    assert "candidates" not in call(client, "lookup_kanji", other, char="叩").json()["result"]


def test_kanji_words_lists_the_words_using_the_kanji(session, vocab, client):
    agent = start(session, kanji_task(session, vocab, "叩"))
    result = call(client, "kanji_words", agent, char="叩").json()["result"]
    assert result["total"] == 1
    assert [(row["surface"], row["reading"], row["glosses"]) for row in result["words"]] == [
        ("袋叩き", "ふくろだたき", ["몰매"]),
    ]
    assert result["words"][0]["reading_type"] in ("모름", "음독", "훈독", "특")
    assert call(client, "kanji_words", agent, char="叩く").json()["ok"] is False


def test_set_kanji_meaning_writes_only_a_blank(session, vocab, client):
    agent = start(session, kanji_task(session, vocab, "叩"))
    assert kanji_of(session, "叩").meaning is None
    body = call(client, "set_kanji_meaning", agent, char="叩", meaning=" 두드릴   고 ", unsure=False, reason="사전의 음 고").json()
    assert body["ok"] is True and body["result"] == {"action": "written", "meaning": "두드릴 고", "needs_review": False}
    kanji = kanji_of(session, "叩")
    assert kanji.meaning == "두드릴 고" and not kanji.needs_review and not kanji.edited
    # 같으면 그대로다
    assert call(client, "set_kanji_meaning", agent, char="叩", meaning="두드릴 고", unsure=False, reason="같다").json()[
        "result"]["action"] == "same"
    # 다르면 지금 값을 두고 고칠 후보로 올린다
    body = call(client, "set_kanji_meaning", agent, char="叩", meaning="칠 고", unsure=False, reason="칠 고가 더 널리 쓰인다").json()
    assert body["result"]["action"] == "proposed" and body["result"]["current"] == "두드릴 고"
    kanji = kanji_of(session, "叩")
    assert kanji.meaning == "두드릴 고" and kanji.needs_review
    fix, = fixes_of(session, kanji)
    assert (fix.field, fix.current, fix.suggestion, fix.found_by, fix.status) == ("뜻", "두드릴 고", "칠 고", "에이전트", "대기")
    assert "칠 고가 더 널리 쓰인다" in fix.reason and "한자 사전의 한국어 음: 고" in fix.reason
    # 같은 후보를 다시 만들지 않는다. 닫힌 뒤에도 그렇다
    assert call(client, "set_kanji_meaning", agent, char="叩", meaning="칠 고", unsure=False, reason="다시").json()[
        "result"]["action"] == "kept"
    review.confirm(session, fix)
    session.commit()
    assert call(client, "set_kanji_meaning", agent, char="叩", meaning="칠 고", unsure=False, reason="또").json()[
        "result"]["action"] == "kept"
    # 내가 지금 뜻을 맞다고 닫았으면 다른 뜻으로도 다시 의심하지 않는다
    assert call(client, "set_kanji_meaning", agent, char="叩", meaning="때릴 고", unsure=False, reason="또").json()[
        "result"]["action"] == "kept"
    assert len(fixes_of(session, kanji)) == 1 and kanji_of(session, "叩").meaning == "두드릴 고"


def test_set_kanji_meaning_keeps_what_i_edited(session, vocab, client):
    agent = start(session, kanji_task(session, vocab, "峠"))
    # 에이전트가 사전을 보는 사이에 내가 뜻을 넣었다. 도구는 부른 때의 값을 읽고 그대로 둔다
    kanji = kanji_of(session, "峠")
    kanji.meaning, kanji.edited = "고개 상", True
    session.commit()
    body = call(client, "set_kanji_meaning", agent, char="峠", meaning="산마루 상", unsure=False, reason="시험").json()
    assert body["ok"] is True and body["result"]["action"] == "kept"
    assert kanji_of(session, "峠").meaning == "고개 상" and fixes_of(session, kanji) == []


def test_set_kanji_meaning_unsure_goes_to_the_review_list(session, vocab, client):
    agent = start(session, kanji_task(session, vocab, "峠"))
    body = call(client, "set_kanji_meaning", agent, char="峠", meaning="고개 상", unsure=True, reason="국자다").json()
    assert body["result"] == {"action": "written", "meaning": "고개 상", "needs_review": True}
    kanji = kanji_of(session, "峠")
    fix, = fixes_of(session, kanji)
    assert kanji.meaning == "고개 상" and kanji.needs_review and fix.reason == review.MEANING_UNSURE


def test_set_kanji_meaning_with_a_sound_the_dictionary_lacks_is_written_and_flagged(session, vocab, client):
    # 한자 사전의 한국어 음(고)에 없는 음이다. 사전이 빠짐없지 않아 거절하지 않고, 넣은 뒤 확인 목록에 올린다
    agent = start(session, kanji_task(session, vocab, "叩"))
    body = call(client, "set_kanji_meaning", agent, char="叩", meaning="두드릴 구", unsure=False, reason="시험").json()
    assert body["result"] == {"action": "written", "meaning": "두드릴 구", "needs_review": True}
    kanji = kanji_of(session, "叩")
    fix, = fixes_of(session, kanji)
    assert kanji.meaning == "두드릴 구" and kanji.needs_review
    assert fix.reason == review.SOUND_NOT_LISTED + "고" and fix.found_by == "코드"


def test_card_meaning_is_not_buried_by_a_closed_agent_candidate(session, notes, vocab, client):
    agent = start(session, kanji_task(session, vocab, "峠"))
    assert call(client, "set_kanji_meaning", agent, char="峠", meaning="고개 상", unsure=False, reason="시험").json()["ok"]
    body = call(client, "set_kanji_meaning", agent, char="峠", meaning="재 상", unsure=False, reason="재라고도 한다").json()
    assert body["result"]["action"] == "proposed"
    kanji = kanji_of(session, "峠")
    review.confirm(session, fixes_of(session, kanji)[0])
    session.commit()
    # 에이전트의 후보를 닫은 뒤에 내가 카드에 그 뜻을 적었다. 카드는 내 자료라서 후보로 다시 오른다
    write(notes, "0001.md", "## 峠 재 상\n0001\n### 훈독\n峠 とうげ 고개\n### 훈\n峠 とうげ\n")
    run_import(session, get_settings(), mode="v2")
    kanji = kanji_of(session, "峠")
    closed, card = fixes_of(session, kanji)
    assert kanji.meaning == "고개 상" and closed.status != "대기"
    assert card.status == "대기" and card.suggestion == "재 상" and card.reason.startswith(review.OTHER_MEANING)


def test_set_kanji_meaning_closes_the_blank_title_candidate(session, notes, client):
    # 카드의 제목에 뜻이 없는 한자가 어휘 노트의 단어에도 들어 있다. 단어 에이전트(C)의 넣기에서 한자 에이전트가 맡는다
    write(notes, "0001.md", "## 峠\n0001\n### 훈독\n峠 とうげ 고개\n### 훈\n峠 とうげ\n")
    write(notes, "어휘/시험.md", "峠道 とうげみち 고갯길\n")
    run = run_import(session, get_settings(), mode="C")
    kanji = kanji_of(session, "峠")
    assert [fix.reason for fix in fixes_of(session, kanji)] == [review.NO_TITLE_MEANING]
    agent = start(session, kanji_task(session, run, "峠"))
    # 카드의 음훈이 있으니 뜻만 채운다
    assert agent.input["fill"] == ["뜻"]
    assert call(client, "set_kanji_meaning", agent, char="峠", meaning="고개 상", unsure=False, reason="시험").json()["ok"]
    assert fixes_of(session, kanji) == [] and not kanji_of(session, "峠").needs_review


@pytest.mark.parametrize("arguments, why", [
    ({"char": "案", "meaning": "책상 안"}, "맡은 한자는 叩"),
    ({"char": "叩", "meaning": "たたく"}, "한글로 쓴"),
    ({"char": "叩", "meaning": "叩 고"}, "한글로 쓴"),
    ({"char": "叩", "meaning": "  "}, "비어 있다"),
    ({"char": "叩", "meaning": "두드리다"}, "훈과 음을 띄어서"),
])
def test_set_kanji_meaning_refuses_and_changes_nothing(session, vocab, client, arguments, why):
    agent = start(session, kanji_task(session, vocab, "叩"))
    body = call(client, "set_kanji_meaning", agent, unsure=False, reason="시험", **arguments).json()
    assert body["ok"] is False and why in body["message"]
    assert kanji_of(session, "叩").meaning is None and kanji_of(session, "案").meaning is None
    assert session.scalar(select(func.count()).select_from(Fix)) == 0


def test_set_kanji_readings_takes_only_dictionary_candidates(session, vocab, client):
    agent = start(session, kanji_task(session, vocab, "叩"))
    kun = {"surface": "叩く", "reading": "たたく"}
    # 후보에 없는 읽기가 하나라도 있으면 아무것도 넣지 않는다
    body = call(client, "set_kanji_readings", agent, char="叩", on=["こう", "きょう"], kun=[kun]).json()
    assert body["ok"] is False and "'きょう'" in body["message"] and "たたく" in body["message"]
    body = call(client, "set_kanji_readings", agent, char="叩", on=[], kun=[{"surface": "叩く", "reading": "なぐる"}]).json()
    assert body["ok"] is False and readings_of(session, "叩") == []
    assert call(client, "set_kanji_readings", agent, char="案", on=["あん"], kun=[]).json()["ok"] is False
    assert readings_of(session, "案") == []

    body = call(client, "set_kanji_readings", agent, char="叩", on=["こう", "こう"], kun=[kun, kun]).json()
    assert body == {"ok": True, "result": {"added": 2}, "message": None}
    assert readings_of(session, "叩") == [("음", "こう", "", "에이전트"), ("훈", "たたく", "叩く", "에이전트")]
    # 음훈이 이미 있으면 덮지 않는다
    body = call(client, "set_kanji_readings", agent, char="叩", on=[], kun=[{"surface": "叩く", "reading": "はたく"}]).json()
    assert body["ok"] is False and "이미 있다" in body["message"]
    assert len(readings_of(session, "叩")) == 2


def test_set_kanji_readings_only_when_the_task_was_asked_to(session, vocab, client):
    # 明은 뜻만 맡았다(fill에 음훈이 없다). 음훈은 넣지 못한다
    agent = start(session, kanji_task(session, vocab, "明"))
    body = call(client, "set_kanji_readings", agent, char="明", on=[], kun=[]).json()
    assert body["ok"] is False and "맡지 않았다" in body["message"]
    # 배열 안에 문자열이 아닌 것이 오면 오류가 아니라 거절이다
    agent = start(session, kanji_task(session, vocab, "叩"))
    body = call(client, "set_kanji_readings", agent, char="叩", on=[["こう"]], kun=[]).json()
    assert body["ok"] is False and "문자열" in body["message"] and readings_of(session, "叩") == []


def test_set_kanji_readings_empty_means_nothing_to_pick(session, vocab, client):
    agent = start(session, kanji_task(session, vocab, "叩"))
    assert call(client, "set_kanji_readings", agent, char="叩", on=[], kun=[]).json()["result"] == {"added": 0}
    assert readings_of(session, "叩") == []


def test_set_kanji_readings_is_off_with_the_setting(session, vocab, client, monkeypatch):
    agent = start(session, kanji_task(session, vocab, "叩"))
    monkeypatch.setenv("YOMORI_PROVISIONAL_READINGS", "0")
    body = call(client, "set_kanji_readings", agent, char="叩", on=["こう"], kun=[]).json()
    assert body["ok"] is False and readings_of(session, "叩") == []


def test_kanji_agent_answer_is_refused_until_it_filled_the_blanks(session, vocab, client):
    settings = get_settings()
    claimed = queue.claim(session, settings, NOW, ["kanji_agent"])["task"]
    task = session.get(Task, claimed["id"])
    assert task.input["fill"] == ["뜻", "음훈"]
    # 도구로 넣지 않고 끝냈다고 하면 받지 않고 다시 시킨다
    outcome = queue.result(session, task.id, {"summary": "뜻을 넣었다"}, 10, NOW)
    assert outcome.status == 400 and "set_kanji_meaning" in outcome.body["message"]
    assert session.get(Task, task.id).status == "대기"
    queue.claim(session, settings, NOW, ["kanji_agent"])
    assert call(client, "set_kanji_meaning", task, char="勘", meaning="헤아릴 감", unsure=False, reason="시험").json()["ok"]
    session.expire_all()
    outcome = queue.result(session, task.id, {"summary": "뜻을 넣었다"}, 10, NOW)
    assert outcome.status == 400 and "set_kanji_readings" in outcome.body["message"]
    queue.claim(session, settings, NOW, ["kanji_agent"])
    assert call(client, "set_kanji_readings", task, char="勘", on=["かん"], kun=[]).json()["ok"]
    session.expire_all()
    assert queue.result(session, task.id, {"summary": "뜻과 음을 넣었다"}, 10, NOW).status == 200
    assert session.get(Task, task.id).status == "끝남"
    assert kanji_of(session, "勘").meaning == "헤아릴 감" and readings_of(session, "勘") == [("음", "かん", "", "에이전트")]
    for bad in ({}, {"summary": ""}, {"summary": "끝", "extra": 1}, []):
        next_task = session.get(Task, queue.claim(session, settings, NOW, ["kanji_agent"])["task"]["id"])
        assert queue.result(session, next_task.id, bad, 1, NOW).status == 400
        next_task.status, next_task.attempts = "대기", 0
        session.commit()


def test_kanji_agent_stops_at_twelve_calls(session, vocab, client):
    agent = start(session, kanji_task(session, vocab, "叩"))
    assert call_limit(agent) == kanji_agent_prompt.CALL_LIMIT == 12
    for _ in range(12):
        assert call(client, "lookup_kanji", agent, char="叩").status_code == 200
    response = call(client, "set_kanji_meaning", agent, char="叩", meaning="두드릴 고", unsure=False, reason="시험")
    assert response.status_code == 429
    session.expire_all()
    assert agent.status == "실패" and agent.reason == "도구 호출이 12번을 넘었다"
    assert kanji_of(session, "叩").meaning is None


# 누가 무엇을 부를 수 있는가

def test_tools_are_bound_to_their_agents(session, vocab, client):
    kanji_agent = start(session, kanji_task(session, vocab, "叩"))
    batch, other_batch = tasks(session, "word_agent", vocab)
    start(session, batch)
    words = {word.surface: word for word in session.scalars(select(Word))}
    inside, outside = words["勘案"], words["明日"]
    assert outside.id in other_batch.target["word"]
    # 한자에 쓰는 도구는 한자 에이전트만
    for name, arguments in (
        ("set_kanji_meaning", {"char": "叩", "meaning": "두드릴 고", "unsure": False, "reason": "시험"}),
        ("set_kanji_readings", {"char": "叩", "on": ["こう"], "kun": []}),
    ):
        response = call(client, name, batch, **arguments)
        assert response.status_code == 403 and response.json()["code"] == "not_allowed"
    assert kanji_of(session, "叩").meaning is None and readings_of(session, "叩") == []
    # 단어에 쓰는 도구는 단어를 보는 에이전트만
    for name, arguments in (
        ("read_words", {}),
        ("propose_fix", {"word_id": inside.id, "field": "읽기", "suggestion": "かんなん", "reason": "시험"}),
        ("add_example", {"word_id": inside.id, "sentence": "状況を勘案して決めた。",
                         "reading": "じょうきょうをかんあんしてきめた", "korean": "상황을 감안해 정했다.", "unsure": False}),
        ("add_relation", {"word_a": inside.id, "word_b": outside.id, "kind": "유의", "note": "시험"}),
        ("set_reading_type", {"word_id": inside.id, "kanji": "勘", "type": "음독"}),
        ("read_card", {}),
    ):
        assert call(client, name, kanji_agent, **arguments).status_code == 403
    assert call(client, "read_card", batch).status_code == 403
    # 단어 에이전트는 자기 묶음의 단어에만 올린다
    body = call(client, "propose_fix", batch, word_id=outside.id, field="읽기", suggestion="あす", reason="시험").json()
    assert body["ok"] is False and "묶음에 든 단어가 아니다" in body["message"]
    assert session.scalar(select(func.count()).select_from(Fix)) == 0
    assert session.scalar(select(func.count()).select_from(Example)) == 0
    assert session.scalar(select(func.count()).select_from(WordRelation)) == 0


# 단어 에이전트의 도구

def test_read_words_and_the_write_tools_change_the_wordbook(session, vocab, client):
    batch = start(session, tasks(session, "word_agent", vocab)[0])
    words = {word.surface: word for word in session.scalars(select(Word))}
    body = call(client, "read_words", batch).json()["result"]
    assert body["note"] == "시험" and body["call_limit"] == call_limit(batch) == 15 * 5 + 10
    assert [row["surface"] for row in body["words"]] == ["勘案", "学校", "袋叩き", "峠", "出発"]
    kanan = body["words"][0]
    assert kanan == {"id": words["勘案"].id, "surface": "勘案", "reading": "かんあん", "glosses": ["감안"],
                     "unknown_kanji": kanan["unknown_kanji"]}

    # 고칠 후보: 값은 그대로고 확인 목록에 오른다
    fix = call(client, "propose_fix", batch, word_id=words["勘案"].id, field="뜻", suggestion="감안, 고려", reason="사전의 뜻").json()
    assert fix["ok"] is True
    session.expire_all()
    assert words["勘案"].needs_review and session.get(Fix, fix["result"]["fix_id"]).found_by == "에이전트"
    # 붙는 꼴은 표현에만
    assert call(client, "propose_fix", batch, word_id=words["勘案"].id, field="붙는 꼴", suggestion="x", reason="y").json()["ok"] is False

    # 읽기 종류: 모름인 연결을 정한다
    link = session.scalar(select(WordKanji).join(Kanji).where(WordKanji.word_id == words["袋叩き"].id, Kanji.char == "叩"))
    link.reading_type = "모름"
    session.commit()
    assert "叩" in next(row for row in call(client, "read_words", batch).json()["result"]["words"]
                       if row["surface"] == "袋叩き")["unknown_kanji"]
    assert call(client, "set_reading_type", batch, word_id=words["袋叩き"].id, kanji="叩", type="훈독").json()["ok"]
    session.expire_all()
    assert link.reading_type == "훈독"

    # 예문과 관련어
    added = call(client, "add_example", batch, word_id=words["勘案"].id, sentence="状況を勘案して決めた。",
                 reading="じょうきょうをかんあんしてきめた", korean="상황을 감안해 정했다.", unsure=False).json()
    assert added["ok"] is True and added["result"]["count"] == 1
    refused = call(client, "add_example", batch, word_id=words["勘案"].id, sentence="考慮して決めた。",
                   reading="こうりょしてきめた", korean="고려해 정했다.", unsure=False).json()
    assert refused["ok"] is False
    related = call(client, "add_relation", batch, word_a=words["勘案"].id, word_b=words["明日"].id, kind="유의", note="시험").json()
    assert related["ok"] is True
    session.expire_all()
    assert [example.sentence for example in session.scalars(select(Example))] == ["状況を勘案して決めた。"]
    assert session.scalar(select(func.count()).select_from(WordRelation)) == 1


def test_expression_batch_reads_pattern_and_examples_and_proposes_their_fixes(session, notes, client):
    write(notes, "표현/문형.md", EXPRESSION)
    run = run_import(session, get_settings(), mode="C")
    batch = start(session, tasks(session, "word_agent", run)[0])
    word = session.scalars(select(Word)).one()
    row, = call(client, "read_words", batch).json()["result"]["words"]
    assert row["pattern"] == "동사 ない형"
    assert row["examples"] == ["行くざるを得ない。 / 가지 않을 수 없다.", "認めざるを得ない。 / 인정하지 않을 수 없다."]

    body = call(client, "propose_example_fix", batch, word_id=word.id, example=1,
                suggestion="行かざるを得ない。 / 가지 않을 수 없다.", reason="동사의 ない형에 붙는다").json()
    assert body["ok"] is True
    fix = session.get(Fix, body["result"]["fix_id"])
    assert (fix.field, fix.current, fix.suggestion) == (
        "예문", "行くざるを得ない。 / 가지 않을 수 없다.", "行かざるを得ない。 / 가지 않을 수 없다.")
    assert fix.note.startswith("예문(行くざるを得ない。): 동사의 ない형에 붙는다")
    assert call(client, "propose_example_fix", batch, word_id=word.id, example=3, suggestion=None, reason="없다").json()["ok"] is False
    assert call(client, "propose_fix", batch, word_id=word.id, field="붙는 꼴", suggestion="동사 ない형(する는 せ)",
                reason="する는 せざる로 붙는다").json()["ok"] is True
    # 표현에는 에이전트가 예문을 쓰지 않는다. 노트의 예문은 그대로다
    refused = call(client, "add_example", batch, word_id=word.id, sentence="認めざるを得ない状況だ。",
                   reading="みとめざるをえないじょうきょうだ", korean="인정하지 않을 수 없는 상황이다.", unsure=False).json()
    assert refused["ok"] is False
    session.expire_all()
    assert word.pattern == "동사 ない형" and len(review.example_values(session, word)) == 2
    # 표현은 묶음을 읽었으면 끝낼 수 있다. 붙는 꼴과 예문은 read_words의 답만으로 판단한다
    assert queue.result(session, batch.id, {"summary": "표현 하나를 봤다", "words_checked": 1}, 10, NOW).status == 200


def test_word_agent_answer_needs_read_words_and_frees_its_words(session, vocab, client):
    settings = get_settings()
    for task in tasks(session, "kanji_agent", vocab):
        task.status = "끝남"
    session.commit()
    claimed = queue.claim(session, settings, NOW, ["word_agent"])["task"]
    task = session.get(Task, claimed["id"])
    outcome = queue.result(session, task.id, {"summary": "끝", "words_checked": 5}, 10, NOW)
    assert outcome.status == 400 and "read_words" in outcome.body["message"]
    # 묶음을 읽기만 하고 끝냈다는 답도 받지 않는다. 단어마다 도구로 본 기록이 있어야 한다
    queue.claim(session, settings, NOW, ["word_agent"])
    rows = call(client, "read_words", task).json()["result"]["words"]
    session.expire_all()
    outcome = queue.result(session, task.id, {"summary": "끝", "words_checked": 5}, 10, NOW)
    assert outcome.status == 400 and "勘案" in outcome.body["message"] and "lookup_word" in outcome.body["message"]
    queue.claim(session, settings, NOW, ["word_agent"])
    for row in rows:
        assert call(client, "lookup_word", task, surface=row["surface"]).json()["ok"]
    session.expire_all()
    # 예문이 셋이 안 되는데 검사하거나 넣으려 한 적도 없으면 받지 않는다
    outcome = queue.result(session, task.id, {"summary": "끝", "words_checked": 5}, 10, NOW)
    assert outcome.status == 400 and "예문이 0개" in outcome.body["message"]
    # 세 번 거절되어 실패로 끝났다. 시험을 잇기 위해 되돌린다
    task.status, task.attempts = "대기", 0
    session.commit()
    queue.claim(session, settings, NOW, ["word_agent"])
    for row in rows:
        assert call(client, "check_example", task, word_id=row["id"], sentence=f"{row['surface']}。",
                    reading=row["reading"]).status_code == 200
    session.expire_all()
    assert queue.result(session, task.id, {"summary": "끝", "words_checked": 5}, 10, NOW).status == 200
    session.expire_all()
    done = set(task.target["word"])
    assert {word.id for word in session.scalars(select(Word)) if word.agent_done} == done


def test_reworded_reason_makes_no_second_candidate(session, vocab, client):
    # 다시 시킨 에이전트는 이유를 다르게 적는다. 같은 칸에 같은 제안이면 같은 후보다
    batch = start(session, tasks(session, "word_agent", vocab)[0])
    word = session.scalar(select(Word).where(Word.surface == "勘案"))
    arguments = {"word_id": word.id, "field": "뜻", "suggestion": "감안, 고려"}
    assert call(client, "propose_fix", batch, reason="사전의 뜻", **arguments).json()["ok"] is True
    body = call(client, "propose_fix", batch, reason="사전에는 고려라는 뜻도 있다", **arguments).json()
    assert body["ok"] is False and "같은 제안" in body["message"]
    # 제안이 다르면 다른 후보다
    assert call(client, "propose_fix", batch, reason="참작이 더 가깝다", **{**arguments, "suggestion": "참작"}).json()["ok"] is True
    assert [fix.suggestion for fix in fixes_of(session, word)] == ["감안, 고려", "참작"]


def test_word_agent_limit_follows_the_batch_size(session, vocab, client):
    small = start(session, tasks(session, "word_agent", vocab)[1])
    assert call_limit(small) == 15 * 2 + 10
    session.add_all([ToolCall(task_id=small.id, tool="read_words", arguments={}, ok=True) for _ in range(40)])
    session.commit()
    assert call(client, "read_words", small).status_code == 429
    session.expire_all()
    assert small.status == "실패" and small.reason == "도구 호출이 40번을 넘었다"


def test_changed_word_moves_from_a_waiting_batch_to_a_new_one(session, notes, vocab):
    before = tasks(session, "word_agent", vocab)
    words = {word.surface: word.id for word in session.scalars(select(Word))}
    write(notes, "어휘/시험.md", VOCAB.replace("고개", "산고개"))
    again = run_import(session, get_settings(), mode="C")
    session.expire_all()
    # 뜻이 바뀐 峠는 앞 넣기의 대기 중인 묶음에서 빠지고 이번 넣기의 묶음에 든다
    assert words["峠"] not in before[0].target["word"] and len(before[0].target["word"]) == 4
    assert [task.target["word"] for task in tasks(session, "word_agent", again)] == [[words["峠"]]]


def test_changed_word_leaves_a_waiting_batch_in_v2_too(session, notes, vocab):
    before = tasks(session, "word_agent", vocab)
    words = {word.surface: word.id for word in session.scalars(select(Word))}
    write(notes, "어휘/시험.md", VOCAB.replace("고개", "산고개"))
    again = run_import(session, get_settings(), mode="v2")
    session.expire_all()
    # v2로 다시 넣으면 그 단어는 v2의 작업이 맡는다. 대기 중인 묶음과 둘이 함께 보지 않는다
    assert words["峠"] not in before[0].target["word"] and len(before[0].target["word"]) == 4
    assert tasks(session, "word_agent", again) == []
    assert [task.target["word"] for task in tasks(session, "check_words", again)] == [[words["峠"]]]


# 워크플로 탭과 한자 정보 화면

def test_workflow_counts_agents_in_their_steps_and_names_each_line(session, vocab):
    steps = {row["key"]: row for row in import_queue.steps(session, vocab, "running")}
    assert (steps["provisional"]["state"], steps["provisional"]["done"], steps["provisional"]["total"]) == ("current", 0, 11)
    # 한자 에이전트가 먼저 돈다. 그동안 단어 에이전트의 단계는 아직 할 일이다
    assert all((steps[key]["state"], steps[key]["done"], steps[key]["total"]) == ("todo", 0, 2)
               for key in ("check", "relate", "example"))
    assert steps["merge"]["state"] == "none"
    for task in tasks(session, "kanji_agent", vocab):
        task.status = "끝남"
    session.commit()
    steps = {row["key"]: row for row in import_queue.steps(session, vocab, "running")}
    assert (steps["provisional"]["state"], steps["provisional"]["done"]) == ("done", 11)
    assert steps["check"]["state"] == "current"
    # 작업 목록: 한자 에이전트는 한자 한 글자, 단어 에이전트는 묶음의 첫 단어 外 n
    rows = trace.run_tasks(session, vocab.id, NOW)
    assert [(row["kind"], row["target"]) for row in rows][:3] == [
        ("kanji_agent", "勘"), ("kanji_agent", "案"), ("kanji_agent", "学"),
    ]
    assert [(row["kind"], row["target"]) for row in rows][-2:] == [
        ("word_agent", "勘案 外 4"), ("word_agent", "日々 外 1"),
    ]


def test_agent_work_counts_kanji_agents_and_word_batches(session, vocab):
    # 단어 에이전트(C)의 "에이전트가 한 일": 한자는 끝난 한자 에이전트 작업의 수, 단어는 단어 에이전트가 답에 적은 수
    work = import_queue.agent_work(session, vocab)
    assert (work["kanji_checked"], work["words_checked"]) == (0, None)
    kanji = tasks(session, "kanji_agent", vocab)
    for task in kanji[:4]:
        task.status, task.output = "끝남", {"summary": "뜻을 넣었다"}
    batches = tasks(session, "word_agent", vocab)
    batches[0].status, batches[0].output = "끝남", {"summary": "끝", "words_checked": 5}
    session.commit()
    work = import_queue.agent_work(session, vocab)
    assert (work["kanji_checked"], work["words_checked"]) == (4, 5)
    # 한자 에이전트가 없는 넣기(B)는 한자를 세지 않는다
    for task in kanji:
        session.delete(task)
    session.commit()
    assert import_queue.agent_work(session, vocab)["kanji_checked"] is None


def test_kanji_screen_shows_processing_while_its_agent_waits(session, vocab, client):
    assert client.get("/api/kanji/叩").json()["processing"] == {"meaning": True, "readings": True}
    assert client.get("/api/kanji/明").json()["processing"] == {"meaning": True, "readings": False}
    for task in tasks(session, "kanji_agent", vocab):
        task.status = "끝남"
    session.commit()
    assert client.get("/api/kanji/叩").json()["processing"] == {"meaning": False, "readings": False}

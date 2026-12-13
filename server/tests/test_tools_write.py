"""v3: B(카드당 에이전트)가 쓰는 쓰기 도구. 값을 바꾸지 않고, 후보와 관계와 예문을 올린다."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from helpers import BACKEND_OPTIONS
from test_import_run import notes, write  # noqa: F401  (fixture)
from yomori.config import get_settings
from yomori.importer.run import run_import
from yomori.main import create_app
from yomori.models import Example, Fix, Kanji, Run, Task, ToolCall, Word, WordKanji, WordRelation

CARD = (
    "## 案 생각 안\n0001\n### 음독\n勘案 かんあん 감안, 고려\n案内 あんない 안내\n### 음\nあん\n\n"
    "## 考 생각할 고\n0002\n### 음독\n考慮 こうりょ 고려\n### 음\nこう\n"
)
EXAMPLES = [
    ("状況を勘案して決めた。", "じょうきょうをかんあんしてきめた"),
    ("費用を勘案する必要がある。", "ひようをかんあんするひつようがある"),
    ("事情を勘案した。", "じじょうをかんあんした"),
    ("意見を勘案して進めた。", "いけんをかんあんしてすすめた"),
]


@pytest.fixture
def setup(session, notes):
    write(notes, "0001.md", CARD)
    run = run_import(session, get_settings(), mode="B")
    agent = Task(kind="card_agent", input={"task_id": 0, "kanji": "案"}, origin="넣기", status="진행 중", run=run)
    session.add(agent)
    session.commit()
    agent.input = {"task_id": agent.id, "kanji": "案"}
    session.commit()
    words = {word.surface: word for word in session.scalars(select(Word))}
    with TestClient(create_app(), backend_options=BACKEND_OPTIONS) as client:
        yield client, agent, words


def call(client, name, **arguments):
    return client.post(f"/api/tools/{name}", json=arguments)


def count(session, model):
    session.expire_all()
    return session.scalar(select(func.count()).select_from(model))


def test_write_tool_refused_for_non_card_agent_task(setup, session):
    client, agent, words = setup
    # 같은 B 넣기의 다른 종류의 작업(카드가 아닌 노트의 check_words 따위)
    other = Task(kind="check_words", input={}, origin="넣기", status="진행 중", run=agent.run)
    session.add(other)
    session.commit()
    assert other.mode == "B"
    response = call(client, "propose_fix", task_id=other.id, word_id=words["勘案"].id, field="읽기",
                    suggestion="かんなん", reason="시험")
    assert response.status_code == 403 and response.json()["code"] == "not_allowed"
    assert call(client, "read_card", task_id=other.id).status_code == 403
    # 읽기 도구는 된다
    assert call(client, "lookup_word", task_id=other.id, surface="勘案").json()["ok"] is True
    assert count(session, Fix) == 0


def test_read_card(setup):
    client, agent, words = setup
    body = call(client, "read_card", task_id=agent.id).json()
    assert body["ok"] is True
    card = body["result"]
    assert (card["kanji"], card["meaning"]) == ("案", "생각 안")
    rows = {row["surface"]: row for row in card["words"]}
    assert set(rows) == {"勘案", "案内"}
    assert rows["勘案"] == {"id": words["勘案"].id, "surface": "勘案", "reading": "かんあん",
                           "glosses": ["감안", "고려"], "reading_type": "음독", "unknown_kanji": []}
    assert rows["案内"]["unknown_kanji"] == ["内"]


def test_propose_fix_does_not_change_value(setup, session):
    client, agent, words = setup
    body = call(client, "propose_fix", task_id=agent.id, word_id=words["勘案"].id, field="뜻",
                suggestion="감안", reason="고려는 考慮의 뜻이다").json()
    assert body["ok"] is True and isinstance(body["result"]["fix_id"], int)
    session.expire_all()
    fix = session.get(Fix, body["result"]["fix_id"])
    assert (fix.field, fix.current, fix.suggestion, fix.found_by, fix.status) == ("뜻", "감안, 고려", "감안", "에이전트", "대기")
    word = session.get(Word, words["勘案"].id)
    assert word.reading == "かんあん" and word.needs_review
    again = call(client, "propose_fix", task_id=agent.id, word_id=words["勘案"].id, field="뜻",
                 suggestion="감안", reason="고려는 考慮의 뜻이다").json()
    assert again["ok"] is False and "이미" in again["message"]
    bad = call(client, "propose_fix", task_id=agent.id, word_id=words["勘案"].id, field="줄",
               suggestion=None, reason="x").json()
    assert bad["ok"] is False
    assert count(session, Fix) == 1


def test_set_reading_type_only_undecided(setup, session):
    client, agent, words = setup
    decided = call(client, "set_reading_type", task_id=agent.id, word_id=words["勘案"].id, kanji="案", type="훈독").json()
    assert decided["ok"] is False and "정해진" in decided["message"]
    link = session.scalar(select(WordKanji).join(Kanji).where(
        WordKanji.word_id == words["勘案"].id, Kanji.char == "勘",
    ))
    link.reading_type = "모름"
    session.commit()
    body = call(client, "set_reading_type", task_id=agent.id, word_id=words["勘案"].id, kanji="勘", type="음독").json()
    assert body["ok"] is True
    session.expire_all()
    assert link.reading_type == "음독"
    wrong = call(client, "set_reading_type", task_id=agent.id, word_id=words["勘案"].id, kanji="勘", type="모름").json()
    assert wrong["ok"] is False


def test_add_example_rejected_without_word_returns_reason(setup, session):
    client, agent, words = setup
    body = call(client, "add_example", task_id=agent.id, word_id=words["勘案"].id, sentence="今日は晴れだ。",
                reading="きょうははれだ", korean="오늘은 맑다.", unsure=False).json()
    assert body["ok"] is False and "勘案" in body["message"]
    assert count(session, Example) == 0
    # MCP 서버를 거쳐도 같은 거절이 글로 돌아온다(예외로 죽지 않는다)
    assert call(client, "add_example", task_id=agent.id, word_id=words["勘案"].id).json()["ok"] is False


def test_fourth_example_rejected(setup, session):
    client, agent, words = setup
    for sentence, reading in EXAMPLES[:3]:
        body = call(client, "add_example", task_id=agent.id, word_id=words["勘案"].id, sentence=sentence,
                    reading=reading, korean="상황을 감안했다.", unsure=False).json()
        assert body["ok"] is True, body
    sentence, reading = EXAMPLES[3]
    fourth = call(client, "add_example", task_id=agent.id, word_id=words["勘案"].id, sentence=sentence,
                  reading=reading, korean="의견을 감안했다.", unsure=False).json()
    assert fourth["ok"] is False and "셋" in fourth["message"]
    session.expire_all()
    rows = session.scalars(select(Example).order_by(Example.id)).all()
    assert len(rows) == 3 and {row.written_by for row in rows} == {"에이전트"}
    assert rows[0].form == "勘案" and rows[0].source_hash


def test_add_relation_duplicate_rejected(setup, session):
    client, agent, words = setup
    first = call(client, "add_relation", task_id=agent.id, word_a=words["勘案"].id, word_b=words["考慮"].id,
                 kind="유의", note="勘案은 사정을 따져 넣는 것").json()
    assert first["ok"] is True
    # 종류가 달라도 같은 짝이면 받지 않는다
    again = call(client, "add_relation", task_id=agent.id, word_a=words["勘案"].id, word_b=words["考慮"].id,
                 kind="동의", note="").json()
    assert again["ok"] is False and "이미" in again["message"]
    same = call(client, "add_relation", task_id=agent.id, word_a=words["勘案"].id, word_b=words["勘案"].id,
                kind="동의", note="").json()
    assert same["ok"] is False
    session.expire_all()
    relation, = session.scalars(select(WordRelation))
    assert (relation.kind, relation.created_by) == ("유의", "에이전트")


def test_target_outside_card_rejected(setup, session):
    client, agent, words = setup
    outside = words["考慮"].id
    fix = call(client, "propose_fix", task_id=agent.id, word_id=outside, field="뜻", suggestion=None, reason="x").json()
    assert fix["ok"] is False and "카드" in fix["message"]
    relation = call(client, "add_relation", task_id=agent.id, word_a=outside, word_b=words["勘案"].id,
                    kind="유의", note="").json()
    assert relation["ok"] is False
    example = call(client, "add_example", task_id=agent.id, word_id=outside, sentence="費用を考慮する。",
                   reading="ひようをこうりょする", korean="비용을 고려한다.", unsure=False).json()
    assert example["ok"] is False
    assert count(session, Fix) == count(session, WordRelation) == count(session, Example) == 0
    assert count(session, ToolCall) == 3


def test_card_agent_may_call_past_sixty_and_stops_at_its_own_limit(setup, session):
    # B-2는 단어마다 예문을 셋 넣는다. 단어 9개인 카드가 61번을 불렀다. 카드당 에이전트의 위는 150이다
    from yomori.tools import TOOL_CALL_LIMIT, call_limit

    client, agent, _ = setup
    assert (call_limit(agent), call_limit(Task(kind="check_words"))) == (150, TOOL_CALL_LIMIT)
    session.add_all([ToolCall(task_id=agent.id, tool="read_card", arguments={}, ok=True) for _ in range(TOOL_CALL_LIMIT)])
    session.commit()
    assert call(client, "read_card", task_id=agent.id).status_code == 200
    session.add_all([ToolCall(task_id=agent.id, tool="read_card", arguments={}, ok=True) for _ in range(150 - 61)])
    session.commit()
    response = call(client, "read_card", task_id=agent.id)
    assert response.status_code == 429
    session.expire_all()
    assert agent.status == "실패" and agent.reason == "도구 호출이 150번을 넘었다"

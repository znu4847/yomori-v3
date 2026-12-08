from datetime import timedelta

import pytest
from sqlalchemy import select

from test_intake import GLOSS, answer, claim, client, clock  # noqa: F401
from yomori.agent.kinds import HANDLERS, OutputError
from yomori.agent.prompts import build_prompt, toolset
from yomori.models import (
    Category, Intake, Recommendation, RecommendationItem, Task, TokenUse, Word, WordCategory, WordGloss,
)
from yomori.recommend import build


@pytest.fixture(autouse=True)
def same_clock(clock, monkeypatch):
    monkeypatch.setattr("yomori.api.recommend.utc_now", clock)


def word(session, surface, reading, *glosses, source="책"):
    row = Word(surface=surface, reading=reading, source=source, agent_done=True)
    session.add(row)
    session.add_all(WordGloss(word=row, position=index, gloss=gloss, written_by="옮겨 적음")
                    for index, gloss in enumerate(glosses, 1))
    session.flush()
    return row


def ask(client, *seeds):
    response = client.post("/api/recommendations", json={"seeds": [{"kind": kind, "id": id} for kind, id in seeds]})
    assert response.status_code == 200, response.text
    return response.json()


def view(client, *seeds):
    response = client.get("/api/recommendations", params={"seeds": ",".join(f"{kind}:{id}" for kind, id in seeds)})
    assert response.status_code == 200, response.text
    return response.json()


def item(surface, reading, glosses=("뜻",), reason="住む과 함께 쓴다. 까닭"):
    return {"surface": surface, "reading": reading, "glosses": list(glosses), "reason": reason}


def test_seeds_are_checked(session, client):
    seed = word(session, "住む", "すむ", "살다")
    session.commit()
    for body in (
        None, [], {}, {"seeds": []}, {"seeds": "word:1"}, {"seeds": [{"kind": "word"}]},
        {"seeds": [{"kind": "kanji", "id": 1}]}, {"seeds": [{"kind": "word", "id": "1"}]},
        {"seeds": [{"kind": "word", "id": True}]}, {"seeds": [{"kind": "word", "id": 0}]},
        {"seeds": [{"kind": "word", "id": 10 ** 30}]}, {"seeds": [{"kind": "word", "id": 1, "label": "x"}]},
        {"seeds": [{"kind": "word", "id": seed.id}] * 2},
        {"seeds": [{"kind": "word", "id": index} for index in range(1, 7)]},
    ):
        response = client.post("/api/recommendations", json=body)
        assert (response.status_code, response.json()["code"]) == (400, "invalid"), body
    for query in ("", "word", "word:x", "word:1,", "kanji:1", "word:1,word:1", "word:01"):
        response = client.get("/api/recommendations", params={"seeds": query})
        assert response.status_code == 400, query
    assert client.post("/api/recommendations", json={"seeds": [{"kind": "category", "id": 9}]}).json() == {
        "code": "not_found", "message": "없는 카테고리다",
    }
    assert client.get("/api/recommendations?seeds=word:99").status_code == 404
    assert session.scalars(select(Task)).all() == []
    # 받은 적이 없는 씨앗은 빈 목록이다.
    assert view(client, ("word", seed.id)) == {
        "seeds": [{"kind": "word", "id": seed.id, "label": "住む"}], "rounds": [], "paused_until": None,
    }


def test_asking_queues_one_task_ahead_of_note_tasks(session, client):
    seed = word(session, "住む", "すむ", "살다", "거주하다")
    category = Category(name="학교")
    session.add(category)
    members = [word(session, f"授業{index}", "じゅぎょう", f"수업{index}") for index in range(12)]
    session.add_all(WordCategory(word=member, category=category, assigned_by="나") for member in members)
    session.add(Task(kind="check_words", input={}, origin="넣기"))
    session.commit()

    got = ask(client, ("category", category.id), ("word", seed.id))
    assert got["seeds"] == [
        {"kind": "category", "id": category.id, "label": "학교"}, {"kind": "word", "id": seed.id, "label": "住む"},
    ]
    round_, = got["rounds"]
    assert (round_["status"], round_["items"], round_["reason"], round_["tokens"]) == ("waiting", [], None, 0)

    task = session.scalars(select(Task).where(Task.kind == "recommend")).one()
    stored = session.scalars(select(Recommendation)).one()
    assert (task.origin, task.target, task.intake_id) == ("화면 입력", {"recommendation": [stored.id]}, None)
    assert stored.task_id == task.id and stored.seed_key == f"category:{category.id},word:{seed.id}"
    seeds = task.input["seeds"]
    assert seeds[1] == {"kind": "word", "surface": "住む", "reading": "すむ", "glosses": ["살다", "거주하다"]}
    assert (seeds[0]["kind"], seeds[0]["name"], len(seeds[0]["words"])) == ("category", "학교", build.CATEGORY_WORDS)
    assert {row["surface"] for row in seeds[0]["words"]} <= {member.surface for member in members}
    assert task.input["exclude"] == []

    # 기다리는 동안 같은 씨앗을 또 보내면 새로 올리지 않는다. 고른 차례가 달라도 같은 씨앗이다.
    assert len(ask(client, ("word", seed.id), ("category", category.id))["rounds"]) == 1
    assert len(session.scalars(select(Task).where(Task.kind == "recommend")).all()) == 1
    # 화면 입력처럼 노트의 작업보다 먼저 나간다.
    assert claim(client, "recommend")["input"] == task.input
    assert "씨앗(seeds)" in build_prompt("recommend", task.input) and toolset("recommend") == "todo"


def test_answer_is_filtered_and_existing_words_are_marked(session, client):
    seed = word(session, "住む", "すむ", "살다")
    word(session, "明日", "あした", "내일")
    session.commit()
    ask(client, ("word", seed.id))
    task = claim(client, "recommend")
    output = {"items": [
        item("勘案", "カンアン", glosses=(" 감안 ", "감안", "고려", "참작", "숙고"), reason="  住む과  함께 쓴다. "),
        item("明日", "あした"),
        item("ググる", "ぐぐる"),
        item("半月", "はんとし"),
        item("住む", "すむ"),
        item("勘案", "かんあん"),
        {"surface": "明日", "reading": "あす", "reason": "뜻이 빠졌다"},
        item("abc", "abc"),
        item("とっくに", "とっくに"),
    ]}
    assert answer(client, task, output, tokens=4100).status_code == 200

    round_, = view(client, ("word", seed.id))["rounds"]
    assert (round_["status"], round_["tokens"]) == ("done", 4100)
    assert [(row["surface"], row["reading"], row["glosses"], row["reason"], row["state"]) for row in round_["items"]] == [
        ("勘案", "かんあん", ["감안", "고려", "참작"], "住む과 함께 쓴다.", "new"),
        ("明日", "あした", ["뜻"], "住む과 함께 쓴다. 까닭", "exists"),
    ]
    assert round_["items"][1]["word_id"] == session.scalars(select(Word).where(Word.reading == "あした")).one().id
    stored = session.scalars(select(Recommendation)).one()
    # 여덟 개까지만 본다. 아홉째(とっくに)는 보지 않는다.
    assert stored.dropped == [
        {"surface": "ググる", "reading": "ぐぐる", "reason": "사전에 없다"},
        {"surface": "半月", "reading": "はんとし", "reason": "읽기가 사전과 다르다(사전: はんつき, はんげつ)"},
        {"surface": "住む", "reading": "すむ", "reason": "씨앗이다"},
        {"surface": "勘案", "reading": "かんあん", "reason": "한 답에 두 번 나왔다"},
        {"surface": "明日", "reading": "あす", "reason": "뜻이나 까닭이 비어 있다"},
        {"surface": "abc", "reading": "abc", "reason": "일본어 표기가 아니다"},
    ]
    # 단어장에는 아무것도 넣지 않는다.
    assert session.scalars(select(Word).where(Word.surface == "勘案")).all() == []


def test_more_leaves_out_what_was_shown(session, client):
    seed = word(session, "住む", "すむ", "살다")
    session.commit()
    ask(client, ("word", seed.id))
    answer(client, claim(client, "recommend"), {"items": [item("勘案", "かんあん"), item("ググる", "ぐぐる")]})

    got = ask(client, ("word", seed.id))
    assert [round_["status"] for round_ in got["rounds"]] == ["done", "waiting"]
    task = claim(client, "recommend")
    assert task["input"]["exclude"] == [
        {"surface": "勘案", "reading": "かんあん"}, {"surface": "ググる", "reading": "ぐぐる"},
    ]
    answer(client, task, {"items": [item("勘案", "かんあん"), item("とっくに", "とっくに")]})
    rounds = view(client, ("word", seed.id))["rounds"]
    assert [[row["surface"] for row in round_["items"]] for round_ in rounds] == [["勘案"], ["とっくに"]]
    assert session.scalars(select(Recommendation).order_by(Recommendation.id.desc())).first().dropped == [
        {"surface": "勘案", "reading": "かんあん", "reason": "전에 보인 추천이다"},
    ]


def test_failed_round_says_why(session, client):
    seed = word(session, "住む", "すむ", "살다")
    session.commit()
    ask(client, ("word", seed.id))
    for _ in range(3):
        task = claim(client, "recommend")
        assert answer(client, task, {"items": "x"}).status_code == 400
    round_, = view(client, ("word", seed.id))["rounds"]
    assert round_["status"] == "failed" and round_["reason"].startswith("출력의 모양이 맞지 않는다")
    # 다시 누르면 새로 묻는다.
    assert [round_["status"] for round_ in ask(client, ("word", seed.id))["rounds"]] == ["failed", "waiting"]


def test_registering_goes_through_add_word(session, client):
    seed = word(session, "住む", "すむ", "살다")
    category, gone = Category(name="학교"), Category(name="지울 것")
    session.add_all([category, gone])
    word(session, "明日", "あした", "내일")
    session.commit()
    ask(client, ("word", seed.id), ("category", category.id), ("category", gone.id))
    answer(client, claim(client, "recommend"), {"items": [item("勘案", "かんあん"), item("明日", "あした")]})
    session.delete(gone)
    session.commit()
    new, existing = session.scalars(select(RecommendationItem).order_by(RecommendationItem.position)).all()

    response = client.post(f"/api/recommendations/items/{new.id}/register")
    assert response.status_code == 200, response.text
    got = response.json()
    registered = session.scalars(select(Word).where(Word.surface == "勘案")).one()
    intake = session.scalars(select(Intake)).one()
    assert got["result"] == "queued" and got["items"][0]["id"] == intake.id
    assert got["item"]["state"] == "registered" and got["item"]["word_id"] == registered.id
    assert got["item"]["intake"] == {"status": "진행 중", "step": "뜻 쓰기", "step_index": 1}
    # 단어 추가와 같은 길이다. 출처만 추천이고 씨앗의 카테고리가 내가 고른 것으로 붙는다.
    assert (registered.reading, registered.source, registered.pos) == ("かんあん", "추천", "명사, する동사, 타동사")
    assert [(link.category_id, link.assigned_by) for link in session.scalars(select(WordCategory).where(
        WordCategory.word_id == registered.id,
    ))] == [(category.id, "나")]
    assert (intake.categories, intake.reading, intake.step) == ([category.id], "かんあん", "뜻 쓰기")
    write = claim(client, "write_gloss")
    assert write["input"]["surface"] == "勘案"
    answer(client, write, GLOSS)

    assert client.post(f"/api/recommendations/items/{new.id}/register").json() == {
        "code": "conflict", "message": "이미 등록한 추천이다",
    }
    other = client.post(f"/api/recommendations/items/{existing.id}/register").json()
    assert other["result"] == "exists" and other["item"]["state"] == "exists"
    assert client.post("/api/recommendations/items/999/register").status_code == 404
    assert client.post("/api/recommendations/items/x/register").status_code == 400


def test_paused_queue_shows_waiting(session, client, clock, monkeypatch):
    monkeypatch.setenv("YOMORI_TOKEN_PAUSE_AT", "1000")
    seed = word(session, "住む", "すむ", "살다")
    session.add(TokenUse(kind="check_words", tokens=1000, used_at=clock.now))
    session.commit()
    got = ask(client, ("word", seed.id))
    assert got["paused_until"] == "2026-12-01T09:00:00+09:00"
    assert got["rounds"][0]["status"] == "waiting"
    clock.now += timedelta(days=1)
    assert view(client, ("word", seed.id))["paused_until"] is None


@pytest.mark.parametrize("output", [
    [], {"items": {}}, {"items": [], "more": 1}, {"items": ["勘案"]},
    {"items": [{"surface": "勘案", "reading": "かんあん", "glosses": [], "reason": "x", "extra": 1}]},
    {"items": [{"surface": "勘案", "reading": 1, "glosses": [], "reason": "x"}]},
    {"items": [{"surface": "勘案", "reading": "かんあん", "glosses": "감안", "reason": "x"}]},
    {"items": [{"surface": "勘案", "reading": "かんあん", "glosses": [1], "reason": "x"}]},
    {"items": [{"surface": "\ud800", "reading": "かんあん", "glosses": [], "reason": "x"}]},
])
def test_shape_errors(output):
    with pytest.raises(OutputError):
        HANDLERS["recommend"].check(Task(input={}), output)


def test_more_than_eight_is_not_a_shape_error():
    output = {"items": [item("勘案", "かんあん")] * 8 + ["x"]}
    HANDLERS["recommend"].check(Task(input={}), output)

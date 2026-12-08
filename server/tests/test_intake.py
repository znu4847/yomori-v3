import os
import time
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from test_admin import BACKEND_OPTIONS
from test_import_run import KANJI_SAMPLE, SAMPLE, write
from yomori import values
from yomori.agent.kinds import HANDLERS, OutputError
from yomori.agent.prompts import build_prompt, toolset
from yomori.config import get_settings
from yomori.importer.run import run_import
from yomori.intake import steps
from yomori.jmdict.load import load
from yomori.kanjidic.load import load as load_kanji
from yomori.main import create_app
from yomori.models import (
    Category, Intake, Kanji, KanjiReading, Memo, MemoLink, SuggestedCategory, Task, TokenUse, Word, WordCategory,
    WordGloss, WordKanji, WordRelation,
)

KST = timezone(timedelta(hours=9))
GLOSS = {"glosses": ["감안", "고려"], "unsure": False}
FOUND = {
    "exists": True, "reading": "ググる", "pos": "동사", "glosses": ["구글로 검색하다"],
    "evidence": [{"url": "https://example.jp/guguru", "quote": "ググるとは"}], "reason": "",
}
NOT_FOUND = {"exists": False, "reading": "", "pos": "", "glosses": [], "evidence": [], "reason": "辻褄의 오타로 보인다"}


class Clock:
    def __init__(self):
        self.now = datetime(2026, 11, 30, 10, 0, tzinfo=KST)

    def __call__(self):
        self.now += timedelta(seconds=1)
        return self.now


@pytest.fixture
def clock(monkeypatch):
    before = os.environ.get("TZ")
    os.environ["TZ"] = "Asia/Seoul"
    time.tzset()
    clock = Clock()
    monkeypatch.setattr("yomori.api.agent.utc_now", clock)
    monkeypatch.setattr("yomori.api.intake.utc_now", clock)
    # 단어 상세의 대기/진행 중도 같은 시계로 본다. 빼면 실제 날짜가 시험의 날과 다를 때 깨진다.
    monkeypatch.setattr("yomori.api.browse.utc_now", clock)
    yield clock
    if before is None:
        del os.environ["TZ"]
    else:
        os.environ["TZ"] = before
    time.tzset()


@pytest.fixture
def client(database, clock):
    load(SAMPLE)
    load_kanji(KANJI_SAMPLE)
    with TestClient(create_app(), backend_options=BACKEND_OPTIONS) as client:
        yield client


def add(client, surface, **body):
    response = client.post("/api/intake", json={"surface": surface, **body})
    assert response.status_code == 200, response.text
    return response.json()


def claim(client, kind=None):
    task = client.post("/api/agent/tasks/claim").json()["task"]
    assert task is not None
    if kind is not None:
        assert task["kind"] == kind
    return task


def answer(client, task, output, tokens=100):
    return client.post(f"/api/agent/tasks/{task['id']}/result", json={"output": output, "tokens": tokens})


def progress(client):
    response = client.get("/api/intake")
    assert response.status_code == 200
    return response.json()


def meanings(task):
    return {"meanings": [
        {"char": row["char"], "meaning": f"뜻 {row['korean'][0] if row['korean'] else '음'}", "unsure": False}
        for row in task["input"]["kanji"]
    ]}


def test_format_is_checked_before_anything_is_saved(session, client):
    for body in (
        {"surface": "勘案", "categories": [10 ** 30]}, {"surface": "勘案", "categories": [0]},
        {}, {"surface": ""}, {"surface": "   "}, {"surface": 3}, {"surface": "kanan"}, {"surface": "勘案!"},
        {"surface": "勘 案"}, {"surface": "감안"}, {"surface": "勘案・"},
        {"surface": "明日", "readings": []}, {"surface": "明日", "readings": "あした"}, {"surface": "明日", "readings": [""]},
        {"surface": "明日", "readings": ["めいにち"]},
        {"surface": "勘案", "categories": ["7"]}, {"surface": "勘案", "categories": [True]}, {"surface": "勘案", "categories": [99]},
        {"surface": "勘案", "force": "yes"},
        ["勘案"],
    ):
        response = client.post("/api/intake", json=body)
        assert (response.status_code, response.json()["code"]) == (400, "invalid"), body
    assert client.post("/api/intake", json={"surface": "勘案", "categories": [99]}).json()["message"] == "없는 카테고리다: 99"
    assert client.post("/api/intake", json={"surface": "a"}).json()["message"] == "일본어 표기로 적는다"
    assert session.scalars(select(Intake)).all() == [] and session.scalars(select(Word)).all() == []


def test_word_in_the_dictionary_is_saved_and_queued(session, client):
    category = Category(name="평가")
    session.add(category)
    session.commit()

    # 앞뒤의 공백은 지우고 본다. 장음 기호와 々도 받는다.
    assert add(client, "ラーメン々") == {"result": "not_in_dict"}
    got = add(client, " 勘案　", categories=[category.id])
    word = session.scalars(select(Word)).one()
    assert got == {"result": "queued", "items": [{
        "id": 1, "surface": "勘案", "reading": "かんあん", "step": "뜻 쓰기", "step_index": 1,
        "status": "진행 중", "word_id": word.id,
    }]}
    assert (word.surface, word.reading, word.source, word.pos) == ("勘案", "かんあん", "화면 입력", "명사, する동사, 타동사")
    assert not word.agent_done and not word.needs_review
    link = session.scalars(select(WordCategory)).one()
    assert (link.word_id, link.category_id, link.assigned_by) == (word.id, category.id, "나")
    intake = session.scalars(select(Intake)).one()
    assert (intake.categories, intake.in_dict, intake.word_id) == ([category.id], True, word.id)
    task = session.scalars(select(Task)).one()
    assert (task.kind, task.origin, task.intake_id, task.target, task.status) == (
        "write_gloss", "화면 입력", intake.id, {"word": [word.id]}, "대기",
    )
    assert task.input == {
        "surface": "勘案", "reading": "かんあん", "pos": ["명사", "する동사", "타동사"],
        "senses": [{"en": ["taking into consideration", "giving consideration (to)"]}],
    }
    detail = client.get(f"/api/words/{word.id}").json()
    assert detail["processing"] == {"step": "뜻 쓰기", "step_index": 1, "status": "진행 중"}
    assert detail["glosses"] == [] and detail["kanji"] == []
    assert detail["categories"] == [{"id": category.id, "name": "평가", "assigned_by": "나"}]

    # 같은 단어를 또 넣으면 있다고 알린다.
    again = add(client, "勘案")
    assert again["result"] == "exists"
    assert again["word"]["readings"] == [{"id": word.id, "reading": "かんあん"}]
    assert again["word"]["processing"] is True
    assert len(session.scalars(select(Task)).all()) == 1


def test_choosing_among_several_readings(session, client):
    assert add(client, "明日") == {"result": "choose_reading", "candidates": [
        {"reading": "あした", "common": True}, {"reading": "あす", "common": True},
        {"reading": "みょうにち", "common": True},
    ]}
    # 흔히 쓰이는 읽기가 앞이다.
    assert add(client, "半月")["candidates"] == [
        {"reading": "はんつき", "common": True}, {"reading": "はんげつ", "common": False},
    ]
    assert session.scalars(select(Word)).all() == [] and session.scalars(select(Intake)).all() == []

    first = add(client, "明日", readings=["あした", "あす", "あした"])
    assert [(item["reading"], item["step"]) for item in first["items"]] == [("あした", "뜻 쓰기"), ("あす", "뜻 쓰기")]
    assert "skipped" not in first
    words = {word.reading: word for word in session.scalars(select(Word))}
    assert set(words) == {"あした", "あす"}
    # 읽기마다 그 읽기에 해당하는 뜻풀이만 싣는다.
    senses = {task.input["reading"]: task.input["senses"] for task in session.scalars(select(Task))}
    assert {"en": ["near future"]} in senses["あす"] and {"en": ["near future"]} not in senses["あした"]

    # 일부만 이미 있으면 없는 것만 올리고, 있던 것은 skipped에 단어 칸으로 담는다.
    second = add(client, "明日", readings=["あす", "みょうにち"])
    assert [item["reading"] for item in second["items"]] == ["みょうにち"]
    assert [(cell["surface"], cell["readings"]) for cell in second["skipped"]] == [
        ("明日", [{"id": words["あす"].id, "reading": "あす"}]),
    ]
    third = add(client, "明日", readings=["あした", "あす"])
    assert third["result"] == "exists"
    assert [reading["reading"] for reading in third["word"]["readings"]] == ["あした", "あす"]
    assert len(session.scalars(select(Intake)).all()) == 3
    # 읽기를 고르지 않고 다시 넣으면 다시 고르게 한다. 단어장에 있는지는 읽기를 고른 뒤에 본다.
    assert add(client, "明日")["result"] == "choose_reading"


def test_reading_already_in_the_wordbook_is_compared_as_hiragana(session, client):
    session.add(Word(surface="勘案", reading="カンアン", source="책", agent_done=True))
    session.commit()
    assert add(client, "勘案")["result"] == "exists"


def test_word_not_in_the_dictionary(session, client):
    assert add(client, "ググる") == {"result": "not_in_dict"}
    assert session.scalars(select(Intake)).all() == [] and session.scalars(select(Task)).all() == []

    got = add(client, "ググる", force=True)
    assert got == {"result": "queued", "items": [{
        "id": 1, "surface": "ググる", "reading": None, "step": None, "step_index": 0,
        "status": "진행 중", "word_id": None,
    }]}
    task = session.scalars(select(Task)).one()
    assert (task.kind, task.input, task.origin, task.intake_id, task.target) == (
        "verify_word", {"surface": "ググる"}, "화면 입력", 1, None,
    )
    assert session.scalars(select(Word)).all() == []
    # 같은 말을 확인하는 중에 또 누르면 줄을 또 만들지 않는다.
    assert add(client, "ググる", force=True) == got
    assert len(session.scalars(select(Task)).all()) == 1
    # 사전에 있는 단어에 force를 켜도 보통의 길로 간다.
    assert add(client, "勘案", force=True)["items"][0]["step"] == "뜻 쓰기"

    # 사전에는 없지만 노트에서 온 단어는 이미 있다고 알린다.
    session.add(Word(surface="叩々叩", reading="たたた", source="책", agent_done=True))
    session.commit()
    known = add(client, "叩々叩", force=True)
    assert known["result"] == "exists" and known["word"]["surface"] == "叩々叩"


def test_steps_run_to_the_end(session, client):
    add(client, "勘案")
    word = session.scalars(select(Word)).one()
    intake = session.scalars(select(Intake)).one()

    task = claim(client, "write_gloss")
    assert answer(client, task, {"glosses": [" 감안 ", "고려", "참작", "헤아림"], "unsure": True}).json() == {"status": "끝남"}
    session.expire_all()
    # 뜻은 셋까지 넣고 에이전트가 썼다고 적는다. 확신이 없다고 하면 확인 필요를 붙인다.
    assert [(g.position, g.gloss, g.written_by) for g in session.scalars(select(WordGloss).order_by(WordGloss.position))] == [
        (1, "감안", "에이전트"), (2, "고려", "에이전트"), (3, "참작", "에이전트"),
    ]
    assert (word.needs_review, word.review_note) == (True, "뜻을 에이전트가 확신하지 못했다")
    # 한자 연결은 코드가 끝낸다. 카드가 없는 한자는 임시로 생기고 읽기 종류는 한자 사전으로 정해진다.
    assert [(k.char, k.status, k.meaning) for k in session.scalars(select(Kanji).order_by(Kanji.id))] == [
        ("勘", "임시", None), ("案", "임시", None),
    ]
    assert [(link.position, link.kanji.char, link.reading_type) for link in session.scalars(
        select(WordKanji).order_by(WordKanji.position)
    )] == [(1, "勘", "음독"), (2, "案", "음독")]
    # 임시 한자의 뜻은 에이전트의 일이라 거기서 기다린다. 단어는 아직 처리 중이다.
    assert (intake.step, intake.status, word.agent_done) == ("임시 한자", "진행 중", False)
    assert progress(client)["active"] == [{
        "id": intake.id, "surface": "勘案", "reading": "かんあん", "step": "임시 한자", "step_index": 3,
        "status": "진행 중", "word_id": word.id,
    }]
    assert client.get(f"/api/words/{word.id}").json()["processing"] == {
        "step": "임시 한자", "step_index": 3, "status": "진행 중",
    }

    task = claim(client, "kanji_meaning")
    assert task["input"] == {"kanji": [
        {"char": "勘", "korean": ["감"], "words": [{"surface": "勘案", "reading": "かんあん", "glosses": ["감안", "고려", "참작"]}]},
        {"char": "案", "korean": ["안"], "words": [{"surface": "勘案", "reading": "かんあん", "glosses": ["감안", "고려", "참작"]}]},
    ]}
    assert answer(client, task, meanings(task)).status_code == 200
    session.expire_all()
    # 카테고리가 하나도 없고, 다루는 메모도 관련 단어의 후보도 없으면 뒤의 세 단계는 그 자리에서 지나간다.
    assert (intake.step, intake.status, intake.reason, word.agent_done) == ("관련 단어", "끝남", None, True)
    assert [k.meaning for k in session.scalars(select(Kanji).order_by(Kanji.id))] == ["뜻 감", "뜻 안"]
    # 여섯 단계가 끝나면 예문을 올린다. 단계가 아니어서 단어는 처리가 끝난 것으로 보인다.
    # 뜻이 생긴 임시 한자에는 음훈을 올린다(35). 이것도 단계가 아니다.
    assert [(task.kind, task.target, task.origin, task.intake_id) for task in session.scalars(
        select(Task).where(Task.status == "대기").order_by(Task.id)
    )] == [
        ("kanji_readings", {"kanji": ["勘", "案"]}, "화면 입력", None),
        ("example", {"word": [word.id]}, "화면 입력", None),
    ]
    assert progress(client) == {
        "active": [], "failed": [],
        "recent_done": [{
            "id": intake.id, "surface": "勘案", "reading": "かんあん", "word_id": word.id,
            "glosses": ["감안", "고려", "참작"], "agent_glosses": True,
        }],
        "paused_until": None,
    }
    detail = client.get(f"/api/words/{word.id}").json()
    assert detail["processing"] is None
    assert detail["glosses"][0] == {"gloss": "감안", "written_by": "에이전트"}
    assert [(k["char"], k["meaning"], k["reading_type"]) for k in detail["kanji"]] == [
        ("勘", "뜻 감", "음독"), ("案", "뜻 안", "음독"),
    ]
    assert [(task.kind, task.status) for task in session.scalars(select(Task))] == [
        ("write_gloss", "끝남"), ("kanji_meaning", "끝남"), ("kanji_readings", "대기"), ("example", "대기"),
    ]


def book_word(session, surface, reading, *glosses, pos="명사", kanji=()):
    word = Word(surface=surface, reading=reading, source="책", pos=pos, agent_done=True)
    session.add(word)
    session.add_all(
        WordGloss(word=word, position=position, gloss=gloss, written_by="옮겨 적음")
        for position, gloss in enumerate(glosses, 1)
    )
    session.add_all(WordKanji(word=word, kanji=item, position=position) for position, item in enumerate(kanji, 1))
    return word


def tidied_memo(session, slug, covers, *, kind="같은 훈 다른 한자", **fields):
    """정리가 끝난 메모. 무엇을 다루는지는 끝난 `memo` 작업의 답에 남아 있다."""
    original = f"{slug}의 원본"
    body = f"# {slug}\n종류: {kind}\n다루는 것: {slug}\n"
    memo = Memo(slug=slug, original=original, kind=kind, body=None if kind == "단어 자료" else body, **fields)
    session.add_all([memo, Task(
        kind="memo", origin="넣기", status="끝남", target={"memo": [slug]}, input={"slug": slug, "original": original},
        output={"kind": kind, "words": [], "covers": covers, "body": body, "additions": []},
    )])
    return memo


def test_category_memo_and_relation_steps(session, client):
    mine, school, economy = categories = [Category(name=name) for name in ("평가", "학교", "경제")]
    plan = Kanji(char="案", status="등록", book_id="0002", meaning="책상 안")
    # 뜻의 맞춤 꼴이 같은 단어와 같은 한자를 쓰는 단어가 단어장에 있다.
    same = book_word(session, "考慮", "こうりょ", "고려")
    shared = book_word(session, "提案", "ていあん", "제안", pos="명사, する동사", kanji=[plan])
    session.add_all([
        *categories, plan, KanjiReading(kanji=plan, kind="음", reading="あん"),
        SuggestedCategory(name="판단", examples=[{"word": same.id, "surface": "考慮"}], status="대기"),
    ])
    covering = tidied_memo(session, "かんあん", {"kanji": ["勘", "案", "難"], "words": [{"surface": "勘案", "reading": "カンアン"}]})
    # 표기가 같아도 읽기가 다르면 그 단어를 다루는 것이 아니다. 한자만 이어진다.
    other_reading = tidied_memo(session, "かんがえ", {"kanji": ["勘"], "words": [{"surface": "勘案", "reading": "かんがえ"}]})
    unrelated = tidied_memo(session, "あう", {"kanji": ["会"], "words": [{"surface": "会う", "reading": "あう"}]})
    # 내가 고친 정리본, 단어로 옮겨져 보이지 않는 메모, 원본이 바뀐 뒤의 답은 보지 않는다.
    edited = tidied_memo(session, "고친 것", {"kanji": ["案"], "words": [{"surface": "勘案", "reading": "かんあん"}]}, edited=True)
    word_notes = tidied_memo(session, "단어", {"kanji": [], "words": [{"surface": "勘案", "reading": "かんあん"}]}, kind="단어 자료")
    stale = tidied_memo(session, "옛것", {"kanji": [], "words": [{"surface": "勘案", "reading": "かんあん"}]})
    stale.original = "고친 원본"
    session.commit()
    session.add(MemoLink(memo=covering, kanji=plan, linked_by="다루는 것"))
    session.commit()

    add(client, "勘案", categories=[mine.id])
    word = session.scalars(select(Word).where(Word.surface == "勘案")).one()
    intake = session.scalars(select(Intake)).one()
    answer(client, claim(client, "write_gloss"), GLOSS)
    task = claim(client, "kanji_meaning")
    assert [row["char"] for row in task["input"]["kanji"]] == ["勘"]
    answer(client, task, meanings(task))

    # 카테고리. 넣기의 묶음과 같은 모양의 입력을 단어 하나로 올린다.
    task = claim(client, "categorize")
    assert task["input"] == {
        "categories": ["경제", "평가", "학교"], "suggested": ["판단"],
        "words": [{"ref": 1, "surface": "勘案", "reading": "かんあん", "glosses": ["감안", "고려"], "pos": "명사, する동사, 타동사"}],
    }
    stored = session.get(Task, task["id"])
    assert (stored.origin, stored.intake_id, stored.target) == ("화면 입력", intake.id, {"word": [word.id]})
    session.expire_all()
    assert (intake.step, intake.status, word.agent_done) == ("카테고리", "진행 중", False)
    assert progress(client)["active"][0]["step_index"] == 4
    # 단어 하나짜리 묶음이라 새 이름은 추천되지 않는다. 기다리는 이름에는 근거가 더해진다.
    assert answer(client, task, {
        "assign": [{"ref": 1, "categories": ["평가", "경제"]}],
        "suggest": [{"name": "판단", "refs": [1]}, {"name": "새 이름", "refs": [1]}],
    }).status_code == 200
    session.expire_all()
    # 창에서 고른 것은 내가 부여한 채로 남고 에이전트의 것이 그 위에 붙는다.
    assert sorted((link.category.name, link.assigned_by) for link in session.scalars(select(WordCategory))) == [
        ("경제", "에이전트"), ("평가", "나"),
    ]
    assert {row.name: [example["surface"] for example in row.examples] for row in session.scalars(select(SuggestedCategory))} == {
        "판단": ["考慮", "勘案"],
    }

    # 메모는 코드가 잇는다. 그 단어와, 그 단어 때문에 생긴 한자를 다루는 메모다. 있는 연결은 건드리지 않는다.
    assert sorted(
        (link.memo.slug, str(link.kanji or link.word), link.linked_by) for link in session.scalars(select(MemoLink))
    ) == [
        ("かんあん", "勘", "다루는 것"), ("かんあん", "勘案 かんあん", "다루는 것"), ("かんあん", "案", "다루는 것"),
        ("かんがえ", "勘", "다루는 것"),
    ]
    assert client.get(f"/api/words/{word.id}").json()["memos"] == [{"slug": "かんあん"}]

    # 관련 단어. 후보는 올릴 때의 단어장에서 모은다.
    task = claim(client, "relate")
    assert session.get(Task, task["id"]).target == {"word": [word.id]}
    row, = task["input"]["words"]
    assert (row["ref"], row["surface"], row["glosses"]) == (1, "勘案", ["감안", "고려"])
    assert [(c["id"], c["surface"], c["why"]) for c in row["candidates"]] == [
        (same.id, "考慮", "뜻"), (shared.id, "提案", "한자"),
    ]
    session.expire_all()
    assert (intake.step, intake.status) == ("관련 단어", "진행 중")
    assert answer(client, task, {"words": [{
        "ref": 1, "relations": [{"id": same.id, "kind": "유의", "note": "考慮는 두루 헤아리는 것"}], "others": [],
    }]}).status_code == 200
    session.expire_all()
    relation = session.scalars(select(WordRelation)).one()
    assert ({relation.word_a_id, relation.word_b_id}, relation.kind) == ({same.id, word.id}, "유의")
    assert (intake.step, intake.status, intake.reason, word.agent_done) == ("관련 단어", "끝남", None, True)
    detail = client.get(f"/api/words/{word.id}").json()
    assert detail["processing"] is None
    assert [(item["word"]["surface"], item["note"]) for item in detail["relations"]["유의"]] == [("考慮", "考慮는 두루 헤아리는 것")]
    assert [task.kind for task in session.scalars(select(Task).where(Task.intake_id == intake.id).order_by(Task.id))] == [
        "write_gloss", "kanji_meaning", "categorize", "relate",
    ]


def test_word_still_in_its_steps_is_not_a_candidate(session, client):
    # 같은 카테고리를 골라 두 단어를 이어서 넣는다. 큐는 앞 단어의 단계를 다 끝낸 뒤 뒤 단어로 간다.
    category = Category(name="시간")
    session.add(category)
    session.commit()
    add(client, "とっくに", categories=[category.id])
    add(client, "すむ", categories=[category.id])
    first, second = session.scalars(select(Word).order_by(Word.id))
    answer(client, claim(client, "write_gloss"), {"glosses": ["벌써"], "unsure": False})
    answer(client, claim(client, "categorize"), {"assign": [{"ref": 1, "categories": []}], "suggest": []})
    session.expire_all()
    # 뒤 단어는 아직 뜻도 없다. 앞 단어의 후보에 넣지 않는다. 후보가 없으니 앞 단어는 그 자리에서 끝난다.
    assert [task.kind for task in session.scalars(select(Task).order_by(Task.id))] == [
        "write_gloss", "write_gloss", "categorize", "example",
    ]
    assert session.get(Intake, 1).status == "끝남"
    answer(client, claim(client, "write_gloss"), {"glosses": ["살다"], "unsure": False})
    answer(client, claim(client, "categorize"), {"assign": [{"ref": 1, "categories": []}], "suggest": []})
    # 그 짝은 뒤 단어의 단계가 한 번 본다.
    task = claim(client, "relate")
    assert session.get(Task, task["id"]).target == {"word": [second.id]}
    assert [(c["id"], c["glosses"], c["why"]) for c in task["input"]["words"][0]["candidates"]] == [
        (first.id, ["벌써"], "카테고리"),
    ]


def test_memo_step_reads_the_latest_answer_and_survives_odd_ones(session, client):
    # 원본을 고쳐 다시 정리한 메모는 끝난 작업이 둘이다. 가장 나중의 답을 본다.
    memo = tidied_memo(session, "まえ", {"kanji": [], "words": [{"surface": "とっくに", "reading": "とっくに"}]})
    session.add(Task(
        kind="memo", origin="넣기", status="끝남", target={"memo": ["まえ"]},
        input={"slug": "まえ", "original": memo.original},
        output={"kind": "같은 훈 다른 한자", "words": [], "covers": {"kanji": [], "words": []}, "body": "", "additions": []},
    ))
    # 관리 화면에서 상태만 바꿔 답이 빈 작업이 있어도 단계가 깨지지 않는다.
    session.add_all([
        Memo(slug="빈 답", original="원본", kind="설명", body="# 빈 답\n종류: 설명\n다루는 것: 없음\n"),
        Task(kind="memo", origin="넣기", status="끝남", target={"memo": ["빈 답"]}, input={"slug": "빈 답", "original": "원본"}),
        tidied_memo(session, "あと", {"kanji": [], "words": [{"surface": "とっくに", "reading": "とっくに"}]}),
    ])
    session.commit()
    add(client, "とっくに")
    answer(client, claim(client, "write_gloss"), {"glosses": ["벌써"], "unsure": False})
    session.expire_all()
    assert session.scalars(select(Intake)).one().status == "끝남"
    assert [link.memo.slug for link in session.scalars(select(MemoLink))] == ["あと"]


def test_failed_category_step_stops_there_and_starts_again(session, client):
    session.add(Category(name="시간"))
    session.commit()
    add(client, "とっくに")
    answer(client, claim(client, "write_gloss"), {"glosses": ["벌써"], "unsure": False})
    task = claim(client, "categorize")
    client.post(f"/api/agent/tasks/{task['id']}/fail", json={"reason": "모양이 세 번 틀렸다", "tokens": 0, "retry": False})
    failed, = progress(client)["failed"]
    assert (failed["step"], failed["reason"], failed["can_retry"]) == (
        "카테고리", "카테고리 단계에서 오류가 났다. 단어는 저장되어 있다", True,
    )
    assert client.post("/api/intake/1/retry").status_code == 200
    answer(client, claim(client, "categorize"), {"assign": [{"ref": 1, "categories": ["시간"]}], "suggest": []})
    session.expire_all()
    intake = session.scalars(select(Intake)).one()
    assert (intake.step, intake.status, intake.word.agent_done) == ("관련 단어", "끝남", True)
    assert [link.assigned_by for link in session.scalars(select(WordCategory))] == ["에이전트"]


def test_import_leaves_the_category_and_relation_tasks_of_screen_words_alone(session, client):
    notes = get_settings().notes_dir
    card = "## 勘 헤아릴 감\n0001\n### 음독\n勘定 かんじょう 계산\n{more}### 음\nかん\n"
    write(notes, "_분류.md", "시간\n")
    write(notes, "0001.md", card.format(more=""))
    run_import(session, get_settings())
    for task in session.scalars(select(Task)):
        task.status = "끝남"
    count = session.scalars(select(Word)).one()
    session.add(WordCategory(word=count, category=session.scalars(select(Category)).one(), assigned_by="나"))
    session.commit()
    add(client, "勘案")
    answer(client, claim(client, "write_gloss"), GLOSS)
    task = claim(client, "kanji_meaning")
    answer(client, task, meanings(task))
    waiting = session.scalars(select(Task).where(Task.status == "대기", Task.kind != "kanji_readings")).one()
    assert (waiting.kind, waiting.origin) == ("categorize", "화면 입력")

    # 그 사이에 그 단어가 노트에도 적혔다. 넣기는 화면 입력이 올린 작업을 지우거나 줄이지 않고 자기 작업을 따로 올린다.
    write(notes, "0001.md", card.format(more="勘案 かんあん 감안\n"))
    run_import(session, get_settings())
    session.expire_all()
    word = session.scalars(select(Word).where(Word.surface == "勘案")).one()
    assert session.get(Task, waiting.id) is not None and waiting.target == {"word": [word.id]}
    assert [task.target for task in session.scalars(select(Task).where(
        Task.kind == "categorize", Task.status == "대기", Task.origin == "넣기",
    ))] == [{"word": [word.id]}]
    # 화면 입력의 작업이 먼저 나간다. 같은 카테고리가 붙어 관련 단어의 후보가 생긴다.
    answer(client, claim(client, "categorize"), {"assign": [{"ref": 1, "categories": ["시간"]}], "suggest": []})
    relate = session.scalars(select(Task).where(Task.kind == "relate")).one()
    assert (relate.origin, relate.status, relate.target) == ("화면 입력", "대기", {"word": [word.id]})
    assert [(c["id"], c["why"]) for c in relate.input["words"][0]["candidates"]] == [(count.id, "카테고리")]

    write(notes, "0001.md", card.format(more="勘案 かんあん 감안, 고려\n"))
    again = run_import(session, get_settings())
    session.expire_all()
    # 그 짝은 화면 입력의 작업이 보고 있으므로 넣기가 다시 올리지 않는다.
    assert session.get(Task, relate.id) is not None and relate.target == {"word": [word.id]}
    assert again.report["tasks"]["relate"] == 0
    assert answer(client, claim(client, "relate"), {"words": [{"ref": 1, "relations": [], "others": []}]}).status_code == 200
    session.expire_all()
    assert session.scalars(select(Intake)).one().status == "끝남"


def test_reading_type_goes_to_the_agent_when_code_cannot_tell(session, client):
    # 日의 카드가 있고 明은 한자 사전에도 없다. 明日 あした는 코드가 가르지 못한다.
    day = Kanji(char="日", status="등록", book_id="0004", meaning="날 일")
    session.add_all([day, KanjiReading(kanji=day, kind="음", reading="にち")])
    session.commit()
    add(client, "明日", readings=["あした"])
    intake = session.scalars(select(Intake)).one()
    answer(client, claim(client, "write_gloss"), {"glosses": ["내일"], "unsure": False})

    task = claim(client, "reading_type")
    assert task["input"] == {"words": [{
        "ref": 1, "surface": "明日", "reading": "あした",
        "kanji": [{"char": "明", "on": [], "kun": []}, {"char": "日", "on": ["にち"], "kun": []}],
    }]}
    session.expire_all()
    assert (intake.step, intake.status) == ("한자 연결", "진행 중")
    types = {"words": [{"ref": 1, "types": [{"char": "明", "type": "특"}, {"char": "日", "type": "특"}], "unsure": False}]}
    assert answer(client, task, types).status_code == 200
    session.expire_all()
    assert [link.reading_type for link in session.scalars(select(WordKanji).order_by(WordKanji.position))] == ["특", "특"]
    # 임시 한자의 뜻은 카드가 없는 明만 채운다.
    task = claim(client, "kanji_meaning")
    assert [row["char"] for row in task["input"]["kanji"]] == ["明"]
    assert session.get(Task, task["id"]).target == {"kanji": ["明"]}
    answer(client, task, meanings(task))
    session.expire_all()
    assert (intake.status, intake.word.agent_done) == ("끝남", True)


def test_provisional_kanji_already_waiting_in_the_import_queue_is_not_asked_twice(session, client):
    session.add_all([Kanji(char="勘", status="임시"), Kanji(char="案", status="임시", meaning="책상 안")])
    session.add(Task(kind="kanji_meaning", input={"kanji": [{"char": "勘", "korean": ["감"], "words": []}]},
                     target={"kanji": ["勘"]}, origin="넣기"))
    session.commit()
    add(client, "勘案")
    answer(client, claim(client, "write_gloss"), GLOSS)
    session.expire_all()
    intake = session.scalars(select(Intake)).one()
    assert (intake.status, intake.word.agent_done) == ("끝남", True)
    assert [task.kind for task in session.scalars(select(Task).where(Task.status == "대기"))] == ["kanji_meaning", "example"]


def test_kana_word_skips_the_kanji_steps(session, client):
    add(client, "とっくに")
    answer(client, claim(client, "write_gloss"), {"glosses": ["벌써"], "unsure": False})
    session.expire_all()
    intake = session.scalars(select(Intake)).one()
    assert (intake.status, intake.step, intake.word.agent_done) == ("끝남", "관련 단어", True)
    assert session.scalars(select(Kanji)).all() == []


def test_wrong_gloss_shapes_are_sent_back(session, client):
    add(client, "勘案")
    task = claim(client, "write_gloss")
    # 모양이 틀리면 400으로 돌려보내고 다시 큐에 선다. 아무것도 넣지 않는다.
    for output in ({"glosses": ["감안"]}, {"glosses": [], "unsure": False}):
        response = answer(client, task, output)
        assert (response.status_code, response.json()["code"]) == (400, "invalid"), output
        task = claim(client, "write_gloss")
    assert session.scalars(select(WordGloss)).all() == []
    stored = session.get(Task, task["id"])
    for output in (
        {"glosses": ["감안", " "], "unsure": False}, {"glosses": "감안", "unsure": False},
        {"glosses": ["감안"], "unsure": "no"}, {"glosses": ["감안"], "unsure": False, "note": ""},
        {"glosses": [3], "unsure": False}, ["감안"],
    ):
        with pytest.raises(OutputError):
            HANDLERS["write_gloss"].check(stored, output)
    HANDLERS["write_gloss"].check(stored, GLOSS)
    # 맞춤 꼴이 같은 뜻과 넷을 넘는 뜻은 돌려보내지 않는다. 넣을 때 앞의 것만 두고 셋까지 넣는다.
    crowded = {"glosses": ["오르다", "(값이) 오르다", "인상되다", " 오르다 ", "뛰다", "솟다"], "unsure": False}
    assert answer(client, task, crowded).json() == {"status": "끝남"}
    assert [g.gloss for g in session.scalars(select(WordGloss).order_by(WordGloss.position))] == ["오르다", "인상되다", "뛰다"]


def test_verified_word_is_saved_with_a_review_note(session, client):
    category = Category(name="인터넷")
    session.add(category)
    session.commit()
    add(client, "ググる", force=True, categories=[category.id])
    intake = session.scalars(select(Intake)).one()
    assert progress(client)["active"][0]["step_index"] == 0

    task = claim(client, "verify_word")
    assert answer(client, task, FOUND, tokens=18000).json() == {"status": "끝남"}
    session.expire_all()
    word = session.scalars(select(Word)).one()
    assert (word.surface, word.reading, word.source, word.pos) == ("ググる", "ググる", "화면 입력", "동사")
    assert (word.needs_review, word.review_note) == (True, "사전에 없어 웹에서 확인함: https://example.jp/guguru")
    assert [(g.gloss, g.written_by) for g in session.scalars(select(WordGloss))] == [("구글로 검색하다", "에이전트")]
    assert [(link.category_id, link.assigned_by) for link in session.scalars(select(WordCategory))] == [(category.id, "나")]
    # 한자가 없는 말이라 카테고리 단계까지 그 자리에서 간다. 고른 카테고리는 이때 붙어 있다.
    assert (intake.reading, intake.word_id, intake.step, intake.status, word.agent_done) == (
        "ググる", word.id, "카테고리", "진행 중", False,
    )
    assert session.get(Task, task["id"]).target == {"word": [word.id]}
    answer(client, claim(client, "categorize"), {"assign": [{"ref": 1, "categories": []}], "suggest": []}, tokens=0)
    session.expire_all()
    assert (intake.step, intake.status, word.agent_done) == ("관련 단어", "끝남", True)
    assert [(link.category_id, link.assigned_by) for link in session.scalars(select(WordCategory))] == [(category.id, "나")]
    done, = progress(client)["recent_done"]
    assert (done["surface"], done["reading"], done["glosses"]) == ("ググる", "ググる", ["구글로 검색하다"])
    assert client.get("/api/status").json()["tokens_today"] == 18000


def test_verified_word_with_kanji_goes_on_to_the_kanji_steps(session, client):
    add(client, "案出", force=True)
    found = {**FOUND, "reading": "あんしゅつ", "pos": "명사", "glosses": ["안출"]}
    answer(client, claim(client, "verify_word"), found)
    session.expire_all()
    intake = session.scalars(select(Intake)).one()
    # 뜻 쓰기는 건너뛰고 한자 연결을 코드가 끝낸 뒤 임시 한자에서 기다린다.
    assert (intake.step, intake.status, intake.word.agent_done) == ("임시 한자", "진행 중", False)
    assert [link.reading_type for link in session.scalars(select(WordKanji).order_by(WordKanji.position))] == ["음독", "음독"]
    task = claim(client, "kanji_meaning")
    answer(client, task, meanings(task))
    session.expire_all()
    assert (intake.status, intake.word.agent_done) == ("끝남", True)


@pytest.mark.parametrize(("output", "reason"), [
    (NOT_FOUND, "辻褄의 오타로 보인다"),
    ({**NOT_FOUND, "reason": " "}, "웹에서도 확인하지 못해 넣지 않았다"),
    ({**FOUND, "evidence": []}, "웹에서 근거를 찾지 못해 넣지 않았다"),
    ({**FOUND, "evidence": [{"url": "사전", "quote": "ググる"}]}, "웹에서 근거를 찾지 못해 넣지 않았다"),
])
def test_unverified_word_is_not_saved(session, client, output, reason):
    add(client, "辻妻", force=True)
    task = claim(client, "verify_word")
    assert answer(client, task, output).json() == {"status": "끝남"}
    assert session.scalars(select(Word)).all() == []
    assert progress(client) == {
        "active": [],
        "failed": [{
            "id": 1, "surface": "辻妻", "reading": None, "step": None, "status": "불가", "reason": reason,
            "word_id": None, "can_retry": False,
        }],
        "recent_done": [], "paused_until": None,
    }
    assert client.post("/api/intake/1/retry").status_code == 409
    assert client.delete("/api/intake/1").status_code == 204
    assert progress(client)["failed"] == []
    # 줄을 지워도 작업의 기록은 남는다.
    assert session.get(Task, task["id"]).intake_id is None


def test_verify_word_shapes(session, client):
    add(client, "ググる", force=True)
    task = claim(client, "verify_word")
    stored = session.get(Task, task["id"])
    for output in (
        {key: value for key, value in FOUND.items() if key != "reason"}, {**FOUND, "exists": "true"},
        {**FOUND, "reading": "guguru"}, {**FOUND, "reading": ""}, {**FOUND, "glosses": []},
        {**FOUND, "glosses": ["검색하다", ""]}, {**FOUND, "evidence": [{"url": "https://a"}]},
        {**FOUND, "evidence": "https://a"}, {**FOUND, "pos": None}, {**NOT_FOUND, "glosses": [1]},
    ):
        with pytest.raises(OutputError):
            HANDLERS["verify_word"].check(stored, output)
    for output in (FOUND, NOT_FOUND, {**FOUND, "evidence": [], "reading": "?"}):
        HANDLERS["verify_word"].check(stored, output)
    response = answer(client, task, {**FOUND, "reading": "guguru"})
    assert response.status_code == 400 and response.json()["message"] == "reading은 가나로만 적는다"


def test_verified_word_that_meanwhile_exists_is_refused(session, client):
    add(client, "ググる", force=True)
    session.add(Word(surface="ググる", reading="ぐぐる", source="책", agent_done=True))
    session.commit()
    answer(client, claim(client, "verify_word"), FOUND)
    failed, = progress(client)["failed"]
    assert (failed["reason"], failed["can_retry"]) == ("이미 단어장에 있는 단어다: ググる ググる", False)
    assert len(session.scalars(select(Word)).all()) == 1


def test_failed_step_can_be_retried_or_dismissed(session, client):
    add(client, "勘案")
    add(client, "とっくに")
    word = session.scalars(select(Word).where(Word.surface == "勘案")).one()
    task = claim(client, "write_gloss")
    failed = client.post(f"/api/agent/tasks/{task['id']}/fail", json={"reason": "Hermes가 1로 끝났다", "tokens": 50})
    assert failed.json() == {"status": "실패", "attempts": 1}
    state = progress(client)
    assert [row["surface"] for row in state["active"]] == ["とっくに"]
    assert state["failed"] == [{
        "id": 1, "surface": "勘案", "reading": "かんあん", "step": "뜻 쓰기", "status": "불가",
        "reason": "뜻 쓰기 단계에서 오류가 났다. 단어는 저장되어 있다", "word_id": word.id, "can_retry": True,
    }]
    # 단어는 저장되어 있고, 줄을 다시 시도하거나 닫을 때까지 처리 중으로 남는다.
    assert client.get(f"/api/words/{word.id}").json()["processing"] == {
        "step": "뜻 쓰기", "step_index": 1, "status": "불가",
    }

    for path in ("/api/intake/2/retry", "/api/intake/99/retry", "/api/intake/x/retry"):
        assert client.post(path).status_code == {"2": 409, "99": 404, "x": 400}[path.split("/")[3]]
    assert client.delete("/api/intake/2").json()["code"] == "conflict"
    assert client.delete("/api/intake/99").json() == {"code": "not_found", "message": "그런 화면 입력이 없다"}
    assert client.delete("/api/intake/x").status_code == 400

    retried = client.post("/api/intake/1/retry")
    assert retried.status_code == 200
    assert retried.json() == {
        "id": 1, "surface": "勘案", "reading": "かんあん", "step": "뜻 쓰기", "step_index": 1,
        "status": "진행 중", "word_id": word.id,
    }
    assert progress(client)["failed"] == []
    # 멈춘 단계의 작업을 새로 올린다. 실패한 작업은 기록으로 남는다. 먼저 등록한 단어라 먼저 나간다.
    again = claim(client, "write_gloss")
    assert again["id"] != task["id"] and again["input"]["surface"] == "勘案"
    assert session.get(Task, task["id"]).status == "실패"

    client.post(f"/api/agent/tasks/{again['id']}/fail", json={"reason": "또", "tokens": 0})
    assert client.delete("/api/intake/1").status_code == 204
    session.expire_all()
    # 닫으면 줄만 지운다. 단어는 남고 처리 중에서 풀린다.
    assert session.get(Intake, 1) is None
    assert (word.surface, word.agent_done) == ("勘案", True)
    assert client.get(f"/api/words/{word.id}").json()["processing"] is None


def test_failed_web_check_can_be_retried(session, client):
    add(client, "ググる", force=True)
    task = claim(client, "verify_word")
    client.post(f"/api/agent/tasks/{task['id']}/fail", json={"reason": "웹 검색이 응답하지 않았다", "tokens": 0})
    failed, = progress(client)["failed"]
    assert (failed["reason"], failed["can_retry"], failed["step"]) == (
        "웹에서 확인하다가 오류가 났다. 단어는 저장하지 않았다", True, None,
    )
    assert client.post("/api/intake/1/retry").json()["status"] == "진행 중"
    again = claim(client, "verify_word")
    assert again["id"] != task["id"] and again["input"] == {"surface": "ググる"}
    answer(client, again, FOUND)
    assert progress(client)["recent_done"][0]["surface"] == "ググる"


def test_broken_step_keeps_what_was_saved_and_stops_there(session, client, monkeypatch):
    def broken(step_session, *_rest):
        # 단계가 무언가를 넣다가 깨진다. 넣던 것은 되돌려져야 한다.
        step_session.add(Kanji(char="勘", status="임시"))
        step_session.flush()
        raise RuntimeError("사전을 열지 못했다")

    monkeypatch.setitem(steps.STARTERS, "한자 연결", broken)
    add(client, "勘案")
    task = claim(client, "write_gloss")
    # 앞 단계의 결과는 받아들여지고 작업은 끝난 것이다. 뜻을 다시 시키지 않는다.
    assert answer(client, task, GLOSS).json() == {"status": "끝남"}
    session.expire_all()
    word = session.scalars(select(Word)).one()
    assert [g.gloss for g in session.scalars(select(WordGloss).order_by(WordGloss.position))] == ["감안", "고려"]
    failed, = progress(client)["failed"]
    assert (failed["step"], failed["reason"], failed["can_retry"]) == (
        "한자 연결", "한자 연결 단계에서 오류가 났다. 단어는 저장되어 있다", True,
    )
    assert not word.agent_done and session.scalars(select(Kanji)).all() == []
    assert client.post("/api/agent/tasks/claim").json()["reason"] == "empty"

    monkeypatch.setitem(steps.STARTERS, "한자 연결", steps.start_link_kanji)
    assert client.post("/api/intake/1/retry").json()["step"] == "임시 한자"
    assert claim(client)["kind"] == "kanji_meaning"


def test_deleted_word_stops_the_row(session, client):
    add(client, "勘案")
    task = claim(client, "write_gloss")
    session.delete(session.scalars(select(Word)).one())
    session.commit()
    assert answer(client, task, GLOSS).status_code == 200
    failed, = progress(client)["failed"]
    assert (failed["reason"], failed["can_retry"], failed["word_id"]) == ("단어가 지워져 더 처리하지 않았다", False, None)


def test_deleted_word_of_a_failed_row_is_not_checked_on_the_web_again(session, client):
    # 웹에서 확인해 넣은 단어가 다음 단계에서 멈춘 뒤 관리 화면에서 지워졌다.
    add(client, "案出", force=True)
    answer(client, claim(client, "verify_word"), {**FOUND, "reading": "あんしゅつ"})
    task = claim(client, "kanji_meaning")
    client.post(f"/api/agent/tasks/{task['id']}/fail", json={"reason": "실패", "tokens": 0})
    failed, = progress(client)["failed"]
    assert (failed["reason"], failed["can_retry"]) == ("임시 한자 단계에서 오류가 났다. 단어는 저장되어 있다", True)
    session.delete(session.scalars(select(Word)).one())
    session.commit()
    failed, = progress(client)["failed"]
    assert (failed["reason"], failed["can_retry"], failed["word_id"]) == ("단어가 지워져 더 처리하지 않았다", False, None)
    assert client.post("/api/intake/1/retry").status_code == 409
    assert session.scalars(select(Task).where(Task.status == "대기")).all() == []


def test_result_that_cannot_be_saved_is_tried_three_times_then_stops(session, client, monkeypatch):
    def broken(*_args):
        raise RuntimeError("넣다가 깨졌다")

    monkeypatch.setitem(HANDLERS, "write_gloss", HANDLERS["write_gloss"].__class__(HANDLERS["write_gloss"].check, broken))
    add(client, "勘案")
    for attempt in (1, 2, 3):
        response = answer(client, claim(client, "write_gloss"), GLOSS, tokens=10)
        assert (response.status_code, response.json()["code"]) == (500, "server_error")
    session.expire_all()
    word = session.scalars(select(Word)).one()
    task = session.scalars(select(Task)).one()
    assert (task.status, task.attempts, task.tokens) == ("실패", 3, 30)
    failed, = progress(client)["failed"]
    assert (failed["reason"], failed["can_retry"], word.agent_done) == (
        "뜻 쓰기 단계에서 오류가 났다. 단어는 저장되어 있다", True, False,
    )
    assert session.scalars(select(WordGloss)).all() == []


def test_step_that_never_answers_stops_the_row_on_the_third_timeout(session, client, clock):
    add(client, "勘案")
    for attempt in (1, 2, 3):
        task = claim(client, "write_gloss")
        clock.now += timedelta(minutes=11)
    # 되돌리는 일은 누가 claim을 부를 때 한다.
    assert client.post("/api/agent/tasks/claim").json()["reason"] == "empty"
    failed, = progress(client)["failed"]
    assert (failed["step"], failed["can_retry"]) == ("뜻 쓰기", True)
    # 늦게 온 결과는 받지 않는다.
    assert answer(client, task, GLOSS).status_code == 409
    assert session.scalars(select(WordGloss)).all() == []


def test_notes_task_does_not_release_a_word_that_still_has_steps(session, client):
    add(client, "勘案")
    word = session.scalars(select(Word)).one()
    # 화면에서 넣은 단어가 처리되는 사이에 노트에도 적혀 넣기가 뜻 맞추기를 올렸다.
    for position, gloss in enumerate(("감안", "고려"), 1):
        session.add(WordGloss(word=word, position=position, gloss=gloss, written_by="옮겨 적음"))
    notes = Task(
        kind="merge_glosses", origin="넣기", target={"word": [word.id]},
        input={"word": {"surface": "勘案", "reading": "かんあん"}, "sources": [
            {"card": "勘", "glosses": ["감안"]}, {"card": "案", "glosses": ["감안", "고려"]},
        ]},
    )
    session.add(notes)
    session.commit()
    # 화면 입력의 작업이 먼저 나간다. 뜻이 이미 있으므로 넣지 않고 다음 단계로 간다.
    answer(client, claim(client, "write_gloss"), {"glosses": ["다른 뜻"], "unsure": False})
    assert [g.gloss for g in session.scalars(select(WordGloss).order_by(WordGloss.position))] == ["감안", "고려"]
    waiting = claim(client, "kanji_meaning")
    merge = claim(client, "merge_glosses")
    assert answer(client, merge, {"result": "merged", "glosses": ["감안", "고려"], "note": ""}).status_code == 200
    session.expire_all()
    # 노트의 작업이 끝나도 단계가 남은 단어는 처리 중이다.
    assert not word.agent_done
    client.post(f"/api/agent/tasks/{waiting['id']}/fail", json={"reason": "실패", "tokens": 0})
    session.expire_all()
    assert not word.agent_done
    # 불가인 줄을 닫으면 풀린다. 다른 작업이 남아 있으면 그 작업이 끝날 때 풀린다.
    again = Task(kind="merge_glosses", origin="넣기", target={"word": [word.id]}, input=notes.input)
    session.add(again)
    session.commit()
    assert client.delete("/api/intake/1").status_code == 204
    session.expire_all()
    assert not word.agent_done
    answer(client, claim(client, "merge_glosses"), {"result": "merged", "glosses": ["감안", "고려"], "note": ""})
    session.expire_all()
    assert word.agent_done


def test_word_detail_processing_follows_the_row(session, client, clock, monkeypatch):
    monkeypatch.setenv("YOMORI_TOKEN_PAUSE_AT", "1000")
    add(client, "とっくに")
    word = session.scalars(select(Word)).one()
    session.add(TokenUse(kind="check_words", tokens=1000, used_at=clock.now))
    session.commit()
    # 큐가 멈춘 동안에는 단어 상세도 대기로 준다.
    assert client.get(f"/api/words/{word.id}").json()["processing"] == {"step": "뜻 쓰기", "step_index": 1, "status": "대기"}
    clock.now += timedelta(days=1)
    answer(client, claim(client, "write_gloss"), {"glosses": ["벌써"], "unsure": False})
    assert client.get(f"/api/words/{word.id}").json()["processing"] is None
    # 끝난 뒤에 넣기가 이 단어에 작업을 다시 올렸다. 끝난 화면 입력의 단계를 보여 주지 않는다.
    session.expire_all()
    word.agent_done = False
    session.commit()
    assert client.get(f"/api/words/{word.id}").json()["processing"] == {"step": None, "step_index": 0, "status": "진행 중"}


def test_screen_words_go_before_notes_and_in_the_order_registered(session, client, clock):
    note_word = Word(surface="明朝", reading="みょうちょう", source="책")
    session.add(note_word)
    session.flush()
    for gloss in ("내일 아침", "명조"):
        session.add(WordGloss(word=note_word, position=1 + (gloss == "명조"), gloss=gloss, written_by="옮겨 적음"))
    session.add(Task(
        kind="merge_glosses", origin="넣기", target={"word": [note_word.id]}, created_at=clock.now - timedelta(days=1),
        input={"word": {"surface": "明朝", "reading": "みょうちょう"}, "sources": [
            {"card": "明", "glosses": ["내일 아침"]}, {"card": "朝", "glosses": ["내일 아침", "명조"]},
        ]},
    ))
    session.commit()
    add(client, "勘案")
    add(client, "とっくに")

    first = claim(client, "write_gloss")
    assert first["input"]["surface"] == "勘案"
    answer(client, first, GLOSS)
    # 먼저 등록한 단어의 다음 단계가 나중에 등록한 단어의 첫 단계보다 먼저다.
    second = claim(client, "kanji_meaning")
    answer(client, second, meanings(second))
    third = claim(client, "write_gloss")
    assert third["input"]["surface"] == "とっくに"
    answer(client, third, {"glosses": ["벌써"], "unsure": False})
    # 노트의 작업은 화면 입력이 다 나간 뒤다.
    assert claim(client)["kind"] == "merge_glosses"
    assert [row["surface"] for row in progress(client)["recent_done"]] == ["とっくに", "勘案"]


def test_progress_lists_newest_first_and_three_done(session, client):
    for surface in ("勘案", "とっくに", "済む", "住む"):
        add(client, surface)
    add(client, "辻妻", force=True)
    state = progress(client)
    assert [row["surface"] for row in state["active"]] == ["辻妻", "住む", "済む", "とっくに", "勘案"]
    assert state["recent_done"] == [] and state["failed"] == []
    for intake in session.scalars(select(Intake).where(Intake.in_dict.is_(True))):
        intake.status = "끝남"
    session.commit()
    state = progress(client)
    assert [row["surface"] for row in state["recent_done"]] == ["住む", "済む", "とっくに"]
    assert [row["surface"] for row in state["active"]] == ["辻妻"]


def test_recent_done_is_in_the_order_finished(session, client):
    # 한자가 없는 말이라 뜻 쓰기 하나로 끝난다.
    for surface in ("とっくに", "すむ", "ノマ"):
        add(client, surface)
    first = claim(client, "write_gloss")
    client.post(f"/api/agent/tasks/{first['id']}/fail", json={"reason": "실패", "tokens": 0})
    for gloss in ("살다", "노마"):
        answer(client, claim(client, "write_gloss"), {"glosses": [gloss], "unsure": False})
    assert [row["surface"] for row in progress(client)["recent_done"]] == ["ノマ", "すむ"]
    # 먼저 등록했지만 다시 시도해서 가장 늦게 끝난 단어가 맨 앞이다.
    client.post("/api/intake/1/retry")
    answer(client, claim(client, "write_gloss"), {"glosses": ["벌써"], "unsure": False})
    assert [row["surface"] for row in progress(client)["recent_done"]] == ["とっくに", "ノマ", "すむ"]


def test_paused_queue_shows_waiting(session, client, clock, monkeypatch):
    monkeypatch.setenv("YOMORI_TOKEN_PAUSE_AT", "1000")
    add(client, "勘案")
    assert progress(client)["paused_until"] is None
    session.add(TokenUse(kind="check_words", tokens=1000, used_at=clock.now))
    session.commit()

    state = progress(client)
    assert state["paused_until"] == "2026-12-01T09:00:00+09:00"
    assert [(row["surface"], row["status"], row["step"]) for row in state["active"]] == [("勘案", "대기", "뜻 쓰기")]
    assert client.post("/api/agent/tasks/claim").json()["reason"] == "token_limit"
    # 멈춘 동안에도 등록은 된다. 줄은 대기로 보인다. 저장하는 값은 진행 중 그대로다.
    assert add(client, "とっくに")["items"][0]["status"] == "대기"
    assert {intake.status for intake in session.scalars(select(Intake))} == {"진행 중"}
    # 09:00이 지나면 저절로 풀린다.
    clock.now += timedelta(days=1)
    state = progress(client)
    assert state["paused_until"] is None and {row["status"] for row in state["active"]} == {"진행 중"}
    assert claim(client)["kind"] == "write_gloss"


def test_import_leaves_the_tasks_of_screen_words_alone(session, client):
    # 화면에서 넣은 단어의 임시 한자가 뜻을 기다리는 사이에 그 한자의 카드가 들어온다.
    add(client, "勘案")
    answer(client, claim(client, "write_gloss"), GLOSS)
    waiting = session.scalars(select(Task).where(Task.status == "대기")).one()
    assert waiting.kind == "kanji_meaning"
    notes = get_settings().notes_dir
    write(notes, "0001.md", "## 勘 헤아릴 감\n0001\n### 음독\n勘定 かんじょう 계산\n### 음\nかん\n")
    run_import(session, get_settings())
    session.expire_all()
    assert session.get(Task, waiting.id) is not None and waiting.target == {"kanji": ["勘", "案"]}
    # 카드의 뜻은 덮이지 않고 줄은 끝까지 간다.
    task = claim(client, "kanji_meaning")
    assert task["id"] == waiting.id
    answer(client, task, meanings(task))
    session.expire_all()
    assert session.scalars(select(Kanji.meaning).where(Kanji.char == "勘")).one() == "헤아릴 감"
    assert session.scalars(select(Intake)).one().status == "끝남"


def test_dictionary_file_missing_is_a_conflict(client):
    get_settings().dictionary_path.unlink()
    response = client.post("/api/intake", json={"surface": "勘案"})
    assert (response.status_code, response.json()["code"]) == (409, "conflict")


def test_prompts_and_step_table():
    prompt = build_prompt("write_gloss", {"surface": "勘案"})
    assert '출력\n{"glosses": ["감안", "고려"], "unsure": false}\n\n입력\n{"surface":"勘案"}' in prompt
    assert "웹에서 찾아 실제로 쓰이는 일본어인지 확인한다" in build_prompt("verify_word", {"surface": "ググる"})
    assert (toolset("verify_word"), toolset("write_gloss")) == ("web", "todo")
    # 단계마다 시작이 하나씩 있다.
    assert tuple(steps.STARTERS) == values.INTAKE_STEP

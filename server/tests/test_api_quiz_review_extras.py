"""오늘의 복습의 덧붙임(33). 새 단어 들이기, 하루 상한, 앞으로 7일의 기한, 단어 상세의 다음 복습 날."""
import random
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session as OrmSession

from test_admin import BACKEND_OPTIONS
from test_api_quiz import add_word, ask
from test_api_quiz_review import DAY, Clock
from yomori.api import quiz as quiz_api
from yomori.api import quiz_review
from yomori.main import create_app
from yomori.models import Kanji, ReviewNewWord, ReviewSetting, ReviewState, Word

GLOSSES = ("공장", "여행", "결과", "학교", "파출소", "지구", "시계", "전화", "의자", "바다", "하늘", "기차", "우산", "편지", "시장",
           "신문", "사진", "약속", "운동", "음식", "건물", "교실", "도로", "병원", "가게", "회사", "공원", "나무", "강물", "다리")


@pytest.fixture
def clock(monkeypatch):
    clock = Clock(DAY)
    monkeypatch.setattr(quiz_review, "clock", clock)
    return clock


@pytest.fixture
def client(database, clock, monkeypatch):
    monkeypatch.setattr(quiz_api, "rng", random.Random(33))
    with TestClient(create_app(), backend_options=BACKEND_OPTIONS) as client:
        yield client


def words(session, count, start=0, **options):
    """뜻이 서로 다른 단어. 표기는 한자 하나와 숫자로 겹치지 않게 만든다(뜻 맞히기로 낼 수 있다)."""
    return [
        add_word(session, f"字{index}", f"じ{index}", (GLOSSES[index % len(GLOSSES)] + str(index),), **options)
        for index in range(start, start + count)
    ]


def review(client):
    response = client.get("/api/quiz/review")
    assert response.status_code == 200, response.text
    return response.json()


def setting(client, **body):
    response = client.put("/api/quiz/review/setting", json=body)
    assert response.status_code == 200, response.text
    return response.json()


def answer(client, word_id, right=True, kind="meaning"):
    response = client.post("/api/quiz/answers", json={"word_id": word_id, "type": kind, "picked": "고른 것", "right": right})
    assert response.status_code == 204, response.text


def review_ids(client, count=100):
    return [question["word_id"] for question in ask(client, "review", count=count)["questions"]]


def seen(session, word_ids):
    session.expire_all()
    for word_id in word_ids:
        session.add(ReviewState(word_id=word_id, stage=0, due=DAY + timedelta(days=30)))
    session.commit()


def test_new_words_come_in_every_day_and_not_again_the_same_day(session, client, clock):
    added = words(session, 25)
    ids = [word.id for word in added]
    body = review(client)
    assert (body["due"], body["reviews"], body["new"], body["held"]) == (10, 0, 10, 0)
    assert (body["new_per_day"], body["daily_cap"]) == (10, 50)
    # 들이는 차례는 id 차례다. 묶음도 그 차례다.
    assert review_ids(client) == ids[:10]
    # 다시 열어도 더 들어오지 않는다.
    assert review(client)["due"] == 10
    for word_id in ids[:4]:
        answer(client, word_id)
    assert review(client)["new"] == 6
    assert review_ids(client) == ids[4:10]
    for word_id in ids[4:10]:
        answer(client, word_id, right=word_id % 2 == 0)
    # 오늘 들인 것을 다 풀면 오늘은 더 들어오지 않는다.
    body = review(client)
    assert (body["due"], body["new"]) == (0, 0)
    assert review_ids(client) == []
    # 다음 날은 어제 푼 열 개가 복습으로, 다음 열 개가 새 단어로 들어온다.
    clock.after(1)
    body = review(client)
    assert (body["reviews"], body["new"]) == (10, 10)
    lines = review_ids(client)
    assert set(lines[:10]) == set(ids[:10]) and lines[10:] == ids[10:20]


def test_zero_new_words_lets_none_in(session, client, clock):
    words(session, 5)
    assert setting(client, new_per_day=0) == {"new_per_day": 0, "daily_cap": 50}
    assert review(client)["due"] == 0
    assert review_ids(client) == []
    clock.after(1)
    assert review(client)["due"] == 0
    assert session.scalars(select(ReviewNewWord)).all() == []


def test_new_words_take_registered_kanji_first_and_skip_what_cannot_be_asked(session, client):
    temporary = Kanji(char="仮", status="임시")
    session.add(temporary)
    session.commit()
    first = add_word(session, "仮名", "かめい", ("가명",))
    session.scalar(select(Kanji).where(Kanji.char == "名")).status = "임시"
    session.commit()
    kana = add_word(session, "これ", "これ", ("이것",))
    hidden = add_word(session, "字甲", "じこう", ("갑",), needs_review=True)
    working = add_word(session, "字乙", "じおつ", ("을",), agent_done=False)
    expression = add_word(session, "字丙", "じへい", ("병",))
    expression.source = "표현 노트"
    session.commit()
    empty = add_word(session, "あれ", "あれ", ())
    registered = words(session, 4)
    already = words(session, 1, start=20)[0]
    seen(session, [already.id])
    setting(client, new_per_day=8)
    # 등록 한자가 든 단어가 먼저(id 차례), 그 뒤에 임시 한자뿐이거나 한자가 없는 단어. 확인 필요, 처리 중, 표현,
    # 낼 수 없는 단어(뜻이 없다), 이미 퀴즈에 나온 단어는 들이지 않는다.
    assert review_ids(client) == [*(word.id for word in registered), first.id, kana.id]
    assert {hidden.id, working.id, expression.id, empty.id, already.id}.isdisjoint(
        session.scalars(select(ReviewNewWord.word_id)))


def test_changing_the_number_the_same_day(session, client):
    ids = [word.id for word in words(session, 20)]
    assert review(client)["new"] == 10
    for word_id in ids[:5]:
        answer(client, word_id)
    # 늘리면 모자란 만큼 더 들인다.
    setting(client, new_per_day=12)
    assert review_ids(client) == ids[5:12]
    # 줄이면 풀지 않은 것을 뒤에서부터 뺀다. 이미 푼 다섯은 오늘 들인 것으로 남는다.
    setting(client, new_per_day=7)
    assert review_ids(client) == ids[5:7]
    setting(client, new_per_day=3)
    assert review(client)["new"] == 0
    setting(client, new_per_day=0)
    assert review_ids(client) == []


def test_unanswered_new_words_come_back_first_the_next_day(session, client, clock):
    ids = [word.id for word in words(session, 20)]
    setting(client, new_per_day=5)
    assert review_ids(client) == ids[:5]
    answer(client, ids[0])
    clock.after(1)
    # 어제 풀지 않은 넷은 다시 새 단어다. 차례가 앞이라 먼저 들어온다. 어제 줄은 지워진다.
    lines = review_ids(client)
    assert lines == [ids[0], *ids[1:6]]
    assert {row.day for row in session.scalars(select(ReviewNewWord))} == {DAY + timedelta(days=1)}


def test_new_word_hidden_after_it_came_in_is_not_asked_or_replaced(session, client):
    added = words(session, 8)
    setting(client, new_per_day=3)
    assert review_ids(client) == [word.id for word in added[:3]]
    word = session.get(Word, added[1].id)
    word.needs_review = True
    session.commit()
    assert review_ids(client) == [added[0].id, added[2].id]
    assert review(client)["new"] == 2


def test_daily_cap_spreads_the_reviews(session, client, clock):
    added = words(session, 30)
    ids = [word.id for word in added]
    setting(client, new_per_day=0, daily_cap=12)
    for offset, word_id in enumerate(ids):
        session.add(ReviewState(word_id=word_id, stage=1, due=DAY - timedelta(days=30 - offset)))
    session.commit()
    body = review(client)
    assert (body["due"], body["reviews"], body["held"]) == (12, 12, 18)
    # 오래 지난 것부터 상한만큼이다. 묶음으로 나눠 받아도 같다.
    first = ask(client, "review", count=10)
    assert [question["word_id"] for question in first["questions"]] == ids[:10]
    assert first["remaining"] == 2
    for word_id in ids[:10]:
        answer(client, word_id, right=word_id % 3 != 0)
    body = review(client)
    assert (body["reviews"], body["held"]) == (2, 18)
    assert review_ids(client) == ids[10:12]
    for word_id in ids[10:12]:
        answer(client, word_id)
    # 오늘 상한만큼 풀었다. 남은 것은 다음 날로 간다.
    body = review(client)
    assert (body["due"], body["held"]) == (0, 18)
    assert review_ids(client) == []
    # 상한을 올리면 그만큼 더 낸다.
    setting(client, daily_cap=15)
    assert review_ids(client) == ids[12:15]
    clock.after(1)
    # 다음 날은 넘었던 것부터(오래 지난 차례) 상한만큼이다. 받기만 하고 풀지 않은 셋과 어제 틀린 것도 기한이 되어 든다.
    wrong = [word_id for word_id in ids[:10] if word_id % 3 == 0]
    body = review(client)
    assert (body["reviews"], body["held"]) == (15, 3 + len(wrong))
    assert review_ids(client) == ids[12:27]


def test_answers_before_due_do_not_use_the_cap(session, client, clock):
    added = words(session, 6)
    setting(client, new_per_day=0, daily_cap=3)
    for word in added[:4]:
        session.add(ReviewState(word_id=word.id, stage=1, due=DAY))
    for word in added[4:]:
        session.add(ReviewState(word_id=word.id, stage=1, due=DAY + timedelta(days=2)))
    session.commit()
    assert review(client)["reviews"] == 3
    # 기한 전의 단어를 다른 묶음에서 풀어도(맞혀도 틀려도) 오늘의 상한은 줄지 않는다.
    answer(client, added[4].id, right=True)
    answer(client, added[5].id, right=False)
    assert review(client)["reviews"] == 3
    # 기한이 된 단어는 어느 묶음에서 풀었든 센다. 같은 날 두 번 풀어도 하나다.
    answer(client, added[0].id, right=False, kind="reading")
    answer(client, added[0].id, right=True)
    assert review(client)["reviews"] == 2
    session.expire_all()
    assert session.scalar(select(ReviewState.reviewed_on).where(ReviewState.word_id == added[0].id)) == DAY


def test_new_words_do_not_count_against_the_cap(session, client):
    ids = [word.id for word in words(session, 10)]
    setting(client, new_per_day=4, daily_cap=1)
    session.add(ReviewState(word_id=ids[9], stage=0, due=DAY))
    session.commit()
    body = review(client)
    assert (body["reviews"], body["new"], body["due"]) == (1, 4, 5)
    # 복습이 먼저이고 새 단어가 뒤다.
    assert review_ids(client) == [ids[9], *ids[:4]]
    for word_id in ids[:4]:
        answer(client, word_id)
    assert review(client)["reviews"] == 1


def test_days_ahead(session, client):
    added = words(session, 10)
    setting(client, new_per_day=0)
    for offset, word in zip((0, 1, 1, 2, 5, 7, 8, -3, 1, 3), added):
        session.add(ReviewState(word_id=word.id, stage=1, due=DAY + timedelta(days=offset)))
    session.get(Word, added[8].id).needs_review = True
    session.commit()
    body = review(client)
    # 내일부터 7일. 기한이 그날인 것만 센다(오늘과 지난 것, 8일 뒤는 들지 않는다). 숨은 단어는 세지 않는다.
    assert body["ahead"] == [
        {"day": (DAY + timedelta(days=day)).isoformat(), "due": due}
        for day, due in ((1, 2), (2, 1), (3, 1), (4, 0), (5, 1), (6, 0), (7, 1))
    ]
    assert body["reviews"] == 2


def test_setting_is_kept_and_checked(session, client):
    assert setting(client, daily_cap=80) == {"new_per_day": 10, "daily_cap": 80}
    assert setting(client, new_per_day=0) == {"new_per_day": 0, "daily_cap": 80}
    session.expire_all()
    stored = session.get(ReviewSetting, 1)
    assert (stored.new_per_day, stored.daily_cap) == (0, 80)
    for body in ({}, [], {"new_per_day": -1}, {"new_per_day": 101}, {"daily_cap": 0}, {"daily_cap": 501},
                 {"daily_cap": "50"}, {"daily_cap": True}, {"new_per_day": 1.5}, {"other": 1}, None):
        response = client.put("/api/quiz/review/setting", json=body)
        assert response.status_code == 400, body
        assert response.json()["code"] == "invalid"
    assert setting(client, new_per_day=100, daily_cap=500) == {"new_per_day": 100, "daily_cap": 500}
    assert setting(client, new_per_day=0, daily_cap=1) == {"new_per_day": 0, "daily_cap": 1}


def test_setting_row_is_made_when_missing(session, client):
    session.delete(session.get(ReviewSetting, 1))
    session.commit()
    assert (review(client)["new_per_day"], review(client)["daily_cap"]) == (10, 50)


def test_word_detail_shows_the_next_review(session, client, clock):
    word = words(session, 1)[0]
    assert client.get(f"/api/words/{word.id}").json()["next_review"] is None
    answer(client, word.id)
    assert client.get(f"/api/words/{word.id}").json()["next_review"] == (DAY + timedelta(days=1)).isoformat()
    # 기한이 지났으면 오늘이다.
    clock.after(5)
    assert client.get(f"/api/words/{word.id}").json()["next_review"] == (DAY + timedelta(days=5)).isoformat()


def test_deleting_a_new_word_removes_its_row_and_lets_the_next_in(session, client):
    added = words(session, 6)
    setting(client, new_per_day=2)
    assert review_ids(client) == [added[0].id, added[1].id]
    session.delete(session.get(Word, added[0].id))
    session.commit()
    # 지운 단어의 줄은 함께 지워지고, 그만큼 다음 단어가 들어온다(숨은 단어와 달리 들인 수에서도 빠진다).
    assert review_ids(client) == [added[1].id, added[2].id]
    assert [row.word_id for row in session.scalars(select(ReviewNewWord))] == [added[1].id, added[2].id]


def test_reading_the_count_again_writes_nothing(session, client, monkeypatch):
    words(session, 12)
    review(client)
    commits = []
    real = OrmSession.commit
    monkeypatch.setattr(OrmSession, "commit", lambda self: (commits.append(1), real(self))[1])
    # 같은 날 다시 읽으면 쓰지 않는다. 묶음을 받아도 같다.
    review(client)
    ask(client, "review")
    assert commits == []


def test_migration_makes_the_default_setting(database):
    from sqlalchemy.orm import Session

    with Session(database[1]) as session:
        stored = session.get(ReviewSetting, 1)
        assert (stored.new_per_day, stored.daily_cap) == (10, 50)
        assert date.today() - stored.updated_at.date() <= timedelta(days=1)

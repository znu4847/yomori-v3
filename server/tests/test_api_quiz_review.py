"""복습 일정(간격 반복). 단어마다의 단계와 기한, 오늘의 복습."""
import random
from collections import Counter
from datetime import date, datetime, timedelta, timezone

import pytest
from alembic import command
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from test_admin import BACKEND_OPTIONS
from test_api_quiz import add_category, add_word, ask
from yomori.api import quiz as quiz_api
from yomori.api import quiz_review
from yomori.main import create_app
from yomori.models import ReviewState, Word, WordRelation
from yomori.notefix import merge_words

DAY = date(2026, 12, 1)
KST = timezone(timedelta(hours=9))


class Clock:
    """바꿔 끼우는 서버의 시각. 날을 넘기며 시험한다."""

    def __init__(self, day: date):
        self.now = datetime(day.year, day.month, day.day, 12, tzinfo=KST)

    def __call__(self) -> datetime:
        return self.now

    def after(self, days: int) -> None:
        self.now += timedelta(days=days)


@pytest.fixture
def clock(monkeypatch):
    clock = Clock(DAY)
    monkeypatch.setattr(quiz_review, "clock", clock)
    return clock


@pytest.fixture
def client(database, clock, monkeypatch):
    monkeypatch.setattr(quiz_api, "rng", random.Random(27))
    with TestClient(create_app(), backend_options=BACKEND_OPTIONS) as client:
        # 27의 규칙(푼 단어만 복습)을 본다. 새 단어 들이기(33)는 test_api_quiz_review_extras.py에서 본다.
        assert client.put("/api/quiz/review/setting", json={"new_per_day": 0}).status_code == 200
        yield client


def answer(client, word, right, kind="meaning", picked="고른 것"):
    response = client.post("/api/quiz/answers", json={"word_id": word.id, "type": kind, "picked": picked, "right": right})
    assert response.status_code == 204, response.text


def state(session, word):
    session.expire_all()
    found = session.scalar(select(ReviewState).where(ReviewState.word_id == word.id))
    return None if found is None else (found.stage, found.due)


def due_count(client):
    body = client.get("/api/quiz/review").json()
    return body["due"]


WORDS = (
    ("工場", "こうじょう", "공장"), ("旅行", "りょこう", "여행"), ("結果", "けっか", "결과"), ("学校", "がっこう", "학교"),
    ("交番", "こうばん", "파출소"), ("地球", "ちきゅう", "지구"), ("時計", "とけい", "시계"), ("電話", "でんわ", "전화"),
)


def add_words(session, count=len(WORDS)):
    return [add_word(session, surface, reading, (gloss,)) for surface, reading, gloss in WORDS[:count]]


def test_intervals_grow_on_right_and_reset_on_wrong(session, client, clock):
    word = add_words(session, 1)[0]
    assert state(session, word) is None
    # 처음 나온 단어는 0단계(하루 뒤)다.
    answer(client, word, True)
    assert state(session, word) == (0, DAY + timedelta(days=1))
    waited = 1
    for stage, days in [(1, 3), (2, 7), (3, 14), (4, 30), (5, 60), (5, 60)]:
        # 기한이 된 날에 맞힌다.
        clock.after(waited)
        answer(client, word, True)
        assert state(session, word) == (stage, clock().date() + timedelta(days=days))
        waited = days
    # 틀리면 처음 단계로 돌아간다. 기한 전이어도 그렇다. 다음 복습은 하루 뒤다.
    clock.after(10)
    answer(client, word, False)
    assert state(session, word) == (0, clock().date() + timedelta(days=1))
    clock.after(1)
    answer(client, word, True)
    assert state(session, word) == (1, clock().date() + timedelta(days=3))


def test_right_before_due_keeps_the_stage(session, client, clock):
    word = add_words(session, 1)[0]
    answer(client, word, True)
    clock.after(1)
    answer(client, word, True)
    assert state(session, word) == (1, DAY + timedelta(days=4))
    # 다른 묶음에서 기한 전에 맞혀도 오르지 않고 기한도 그대로다.
    for _ in range(2):
        clock.after(1)
        answer(client, word, True, "reading")
        assert state(session, word) == (1, DAY + timedelta(days=4))
    # 기한이 지나서 맞히면 오른다. 다음 복습은 그날부터 센다.
    clock.after(5)
    answer(client, word, True)
    assert state(session, word) == (2, clock().date() + timedelta(days=7))


def test_first_answer_starts_at_the_first_stage_even_if_wrong(session, client):
    word = add_words(session, 1)[0]
    answer(client, word, False, "reading", "こうしょう")
    assert state(session, word) == (0, DAY + timedelta(days=1))


def test_one_stage_a_day(session, client, clock):
    word = add_words(session, 1)[0]
    answer(client, word, True)
    clock.after(1)
    # 같은 날 여러 번(다른 유형으로도) 맞혀도 한 단계만 오른다.
    for kind in ("meaning", "reading", "meaning"):
        answer(client, word, True, kind)
    assert state(session, word) == (1, clock().date() + timedelta(days=3))
    # 같은 날 틀리면 처음으로. 그 뒤에 그날 맞혀도 오르지 않는다.
    answer(client, word, False)
    answer(client, word, True)
    assert state(session, word) == (0, clock().date() + timedelta(days=1))
    clock.after(1)
    answer(client, word, True)
    assert state(session, word) == (1, clock().date() + timedelta(days=3))


def test_day_follows_the_server_clock_at_midnight(session, client, clock):
    word = add_words(session, 1)[0]
    clock.now = datetime(2026, 12, 1, 23, 59, tzinfo=KST)
    answer(client, word, True)
    assert state(session, word) == (0, date(2026, 12, 2))
    # 1분 뒤는 다음 날이다. 오늘의 복습에 나오고, 맞히면 오른다.
    clock.now = datetime(2026, 12, 2, 0, 0, tzinfo=KST)
    assert due_count(client) == 1
    assert client.get("/api/quiz/review").json()["today"] == "2026-12-02"
    answer(client, word, True)
    assert state(session, word) == (1, date(2026, 12, 5))


def test_today_uses_the_server_time_zone(monkeypatch):
    # 기본 시각은 서버 기기의 시간대가 붙은 지금이다.
    assert quiz_review.clock().tzinfo is not None
    monkeypatch.setattr(quiz_review, "clock", lambda: datetime(2026, 12, 2, 0, 30, tzinfo=KST))
    assert quiz_review.today() == date(2026, 12, 2)


def test_only_words_that_were_asked_are_due(session, client, clock):
    words = add_words(session, 4)
    assert due_count(client) == 0
    assert ask(client, "review") == {"questions": [], "remaining": 0}
    answer(client, words[0], True)
    answer(client, words[1], False)
    # 오늘 푼 단어는 오늘 다시 나오지 않는다.
    assert due_count(client) == 0
    clock.after(1)
    assert due_count(client) == 2
    batch = ask(client, "review")
    assert sorted(question["word_id"] for question in batch["questions"]) == sorted([words[0].id, words[1].id])
    assert batch["remaining"] == 0


def test_hidden_words_keep_their_state_and_are_not_asked(session, client, clock):
    words = add_words(session, 3)
    for word in words:
        answer(client, word, True)
    clock.after(2)
    assert due_count(client) == 3
    # 처리 중이 되거나 확인 필요가 되면 내지 않는다. 기한과 단계는 그대로다.
    words[0].agent_done = False
    words[1].needs_review = True
    session.commit()
    assert due_count(client) == 1
    assert [question["word_id"] for question in ask(client, "review")["questions"]] == [words[2].id]
    assert state(session, words[0]) == state(session, words[1]) == (0, DAY + timedelta(days=1))
    # 다시 보이면 기한이 지난 그대로 나온다.
    words[0].agent_done = True
    words[1].needs_review = False
    session.commit()
    assert due_count(client) == 3


def test_most_overdue_first(session, client, clock):
    words = add_words(session)
    # 날마다 하나씩 처음 푼다. 기한은 그다음 날이다.
    for word in words:
        answer(client, word, True)
        clock.after(1)
    clock.after(5)
    assert due_count(client) == len(words)
    batch = ask(client, "review", count=3)
    assert [question["word_id"] for question in batch["questions"]] == [word.id for word in words[:3]]
    assert batch["remaining"] == len(words) - 3
    rest = ask(client, "review", exclude=[word.id for word in words[:3]], count=3)
    assert [question["word_id"] for question in rest["questions"]] == [word.id for word in words[3:6]]
    # 범위는 걸지 않는다.
    category = add_category(session, "학교")
    assert len(ask(client, "review", category_id=category.id)["questions"]) == len(words)


def test_same_due_words_are_shuffled(session, client, clock):
    words = add_words(session)
    for word in words:
        answer(client, word, True)
    clock.after(1)
    orders = {tuple(question["word_id"] for question in ask(client, "review")["questions"]) for _ in range(5)}
    assert len(orders) > 1
    assert all(sorted(order) == sorted(word.id for word in words) for order in orders)


def test_types_are_mixed_from_what_the_word_can_be_asked(session, client, clock):
    words = add_words(session)
    kana = add_word(session, "すごい", "すごい", ("굉장하다",))
    for word in [*words, kana]:
        answer(client, word, True)
    clock.after(1)
    seen = Counter()
    for _ in range(20):
        for question in ask(client, "review")["questions"]:
            kind = question["type"]
            seen[kind] += 1
            answer_text = question["options"][question["answer"]]
            assert len(question["options"]) == 4 and len(set(question["options"])) == 4
            if kind == "reading":
                assert answer_text == question["reading"]
            elif kind == "meaning":
                assert answer_text == ", ".join(question["glosses"])
            elif kind == "surface":
                assert answer_text == question["surface"]
            # 가나뿐인 단어는 읽기 맞히기와 표기 맞히기로 내지 않는다.
            if question["word_id"] == kana.id:
                assert kind not in {"reading", "surface"}
    # 이 단어장으로 낼 수 있는 유형은 뜻, 읽기, 표기다. 그 가운데서 섞인다.
    counts = client.get("/api/quiz/types").json()["askable"]
    assert set(seen) == {kind for kind, count in counts.items() if count}
    assert set(seen) >= {"meaning", "reading"}


def test_relation_types_join_when_the_word_has_them(session, client, clock):
    words = add_words(session)
    session.add(WordRelation(word_a=words[0], word_b=words[1], kind="유의", created_by="에이전트"))
    session.commit()
    answer(client, words[0], True)
    clock.after(1)
    kinds = {ask(client, "review")["questions"][0]["type"] for _ in range(40)}
    assert "synonym" in kinds


def test_words_that_cannot_be_asked_now_are_not_counted(session, client, clock):
    word = add_word(session, "工場", "こうじょう", ("공장",))
    answer(client, word, True)
    clock.after(1)
    # 단어가 하나뿐이면 뜻 맞히기의 오답을 만들 수 없고 읽기 맞히기만 남는다.
    assert due_count(client) == 1
    assert {question["type"] for question in ask(client, "review")["questions"]} == {"reading"}
    kana = add_word(session, "すごい", "すごい", ("굉장하다",))
    answer(client, kana, True)
    clock.after(1)
    # すごい는 읽기로 낼 수 없고 뜻의 오답이 하나뿐이라 지금은 낼 수 없다.
    assert due_count(client) == 1


def test_answering_review_questions_moves_them_out_of_today(session, client, clock):
    words = add_words(session)
    for word in words:
        answer(client, word, True)
    clock.after(1)
    batch = ask(client, "review", count=4)
    for question in batch["questions"][:2]:
        answer(client, session.get(Word, question["word_id"]), True, question["type"])
    for question in batch["questions"][2:]:
        answer(client, session.get(Word, question["word_id"]), False, question["type"])
    assert due_count(client) == len(words) - 4
    ids = [question["word_id"] for question in batch["questions"]]
    assert [state(session, session.get(Word, id))[0] for id in ids] == [1, 1, 0, 0]


def test_review_request_is_validated(client):
    assert client.post("/api/quiz", json={"type": "review", "count": 0}).status_code == 400
    assert client.post("/api/quiz", json={"type": "review", "exclude": ["1"]}).status_code == 400
    assert client.post("/api/quiz", json={"type": "reviews"}).status_code == 400
    # 답은 그 문제의 유형으로 남긴다. review는 유형이 아니다.
    response = client.post("/api/quiz/answers", json={"word_id": 1, "type": "review", "picked": "x", "right": True})
    assert response.status_code == 400


def test_unknown_word_answer_makes_no_state(session, client):
    response = client.post("/api/quiz/answers", json={"word_id": 999, "type": "meaning", "picked": "x", "right": True})
    assert response.status_code == 404
    assert session.scalars(select(ReviewState)).all() == []


def test_state_goes_with_the_word(session, client):
    word = add_words(session, 1)[0]
    answer(client, word, True)
    session.delete(session.get(Word, word.id))
    session.commit()
    assert session.scalars(select(ReviewState)).all() == []


@pytest.mark.parametrize("sooner", ["source", "target"])
def test_merging_words_keeps_the_sooner_due(session, client, clock, sooner):
    source, target = add_words(session, 2)
    first, later = (source, target) if sooner == "source" else (target, source)
    answer(client, first, True)
    clock.after(1)
    answer(client, later, True)
    session.expire_all()
    merge_words(session, session.get(Word, source.id), session.get(Word, target.id))
    session.commit()
    rows = session.scalars(select(ReviewState)).all()
    assert [(row.word_id, row.due) for row in rows] == [(target.id, DAY + timedelta(days=1))]


def test_merging_moves_the_only_state(session, client):
    source, target = add_words(session, 2)
    answer(client, source, False)
    session.expire_all()
    merge_words(session, session.get(Word, source.id), session.get(Word, target.id))
    session.commit()
    assert [(row.word_id, row.stage) for row in session.scalars(select(ReviewState))] == [(target.id, 0)]


def test_migration_brings_in_words_already_answered(database):
    """0012는 이미 푼 단어를 0단계로 들인다. 기한은 마지막으로 푼 날(서버의 시간대)의 다음 날이다."""
    config, engine = database
    command.downgrade(config, "0010")
    with engine.begin() as connection:
        for id, surface in ((1, "工場"), (2, "旅行"), (3, "結果")):
            connection.execute(text(
                "INSERT INTO word (id, surface, reading, source, agent_done, needs_review, edited, created_at, updated_at)"
                " VALUES (:id, :surface, 'よみ', '책', 1, 0, 0, '2026-11-29 00:00:00', '2026-11-29 00:00:00')"
            ), {"id": id, "surface": surface})
        rows = [(1, "reading", "2026-11-28 10:00:00"), (1, "meaning", "2026-11-29 03:00:00"), (2, "reading", "2026-11-29 05:00:00")]
        for word_id, kind, at in rows:
            connection.execute(text(
                "INSERT INTO quiz_tally (word_id, type, asked, right, updated_at) VALUES (:word, :kind, 1, 1, :at)"
            ), {"word": word_id, "kind": kind, "at": at})
    command.upgrade(config, "head")
    local = lambda at: datetime.fromisoformat(at).replace(tzinfo=timezone.utc).astimezone().date()
    with engine.connect() as connection:
        found = connection.execute(text("SELECT word_id, stage, due FROM review_state ORDER BY word_id")).all()
    assert [tuple(row) for row in found] == [
        (1, 0, str(local("2026-11-29 03:00:00") + timedelta(days=1))),
        (2, 0, str(local("2026-11-29 05:00:00") + timedelta(days=1))),
    ]


def test_count_matches_every_type_on_the_sample(session, client, clock):
    """싼 유형부터 보고 넘기는 수가, 모든 유형을 모든 단어로 세운 것과 같다. 묶음의 단어도 모두 문제가 된다."""
    from test_sample import run_sample

    assert run_sample().returncode == 0
    for word_id in session.scalars(select(Word.id)):
        session.add(ReviewState(word_id=word_id, stage=0, due=DAY))
    session.commit()
    book = quiz_api.Wordbook(session)
    words = [entry for entry in book.entries.values()]
    every = set()
    for kind in quiz_api.QUIZ_TYPE:
        every |= {entry.id for entry in quiz_api._maker(kind, book, words).askable}
    assert {entry.id for entry in quiz_api.review_lines(book, set())} == every
    assert due_count(client) == len(every)
    asked = []
    while True:
        batch = ask(client, "review", exclude=asked)
        assert len(batch["questions"]) == min(10, len(every) - len(asked))
        asked += [question["word_id"] for question in batch["questions"]]
        if not batch["remaining"]:
            break
    assert sorted(asked) == sorted(every)

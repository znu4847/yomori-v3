import random
from collections import Counter

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from test_admin import BACKEND_OPTIONS
from test_sample import run_sample
from yomori.api import random as random_api
from yomori.main import create_app
from yomori.models import Kanji, Word

NOTHING = {"code": "not_found", "message": "뽑을 한자나 단어가 없다"}


@pytest.fixture
def client(database, monkeypatch):
    monkeypatch.setattr(random_api, "rng", random.Random(11))
    with TestClient(create_app(), backend_options=BACKEND_OPTIONS) as client:
        yield client


def roll(client, times, exclude=None):
    params = {"exclude": exclude} if exclude else None
    picks = []
    for _ in range(times):
        response = client.get("/api/random", params=params)
        assert response.status_code == 200
        picks.append(response.json())
    return picks


def add_words(session, *surfaces, agent_done=True):
    words = [Word(surface=surface, reading="よみ", source="책", agent_done=agent_done) for surface in surfaces]
    session.add_all(words)
    session.commit()
    return words


def add_kanji(session, chars, status="등록"):
    session.add_all([Kanji(char=char, status=status) for char in chars])
    session.commit()


def test_sample_rolls_kanji_and_done_words(session, client):
    assert run_sample().returncode == 0
    registered = set(session.scalars(select(Kanji.char).where(Kanji.status == "등록")))
    temporary = set(session.scalars(select(Kanji.char).where(Kanji.status == "임시")))
    done = {word.id: word.surface for word in session.scalars(select(Word).where(Word.agent_done.is_(True)))}
    processing = set(session.scalars(select(Word.id).where(Word.agent_done.is_(False))))
    assert temporary and processing

    picks = roll(client, 600)
    kanji = {pick["char"] for pick in picks if pick["kind"] == "kanji"}
    words = {pick["id"] for pick in picks if pick["kind"] == "word"}
    assert kanji and kanji <= registered
    assert words and words <= set(done)
    assert all(pick == {"kind": "kanji", "char": pick["char"]} for pick in picks if pick["kind"] == "kanji")
    assert all(
        pick == {"kind": "word", "id": pick["id"], "surface": done[pick["id"]]}
        for pick in picks if pick["kind"] == "word"
    )
    # 단어는 30개뿐이다. 이 씨앗으로 600번을 굴리면 모두 한 번은 나온다.
    assert words == set(done)


def test_half_and_half_then_even(session, client):
    add_kanji(session, "明日工場")
    add_words(session, "説明")

    picks = roll(client, 800)
    kinds = Counter(pick["kind"] for pick in picks)
    # 한자가 넷, 단어가 하나여도 반반이다.
    assert 340 <= kinds["word"] <= 460
    chars = Counter(pick["char"] for pick in picks if pick["kind"] == "kanji")
    assert set(chars) == set("明日工場")
    assert all(60 <= count <= 150 for count in chars.values())


def test_other_side_when_one_is_empty(session, client):
    add_kanji(session, "明日")
    add_kanji(session, "勘", status="임시")
    add_words(session, "勘案", agent_done=False)
    assert {pick["char"] for pick in roll(client, 40)} == set("明日")

    session.query(Kanji).delete()
    done, = add_words(session, "説明")
    assert roll(client, 20) == [{"kind": "word", "id": done.id, "surface": "説明"}] * 20


def test_exclude_skips_the_open_item(session, client):
    add_kanji(session, "明日")
    first, second = add_words(session, "説明", "工場")

    picks = roll(client, 200, exclude="kanji:明")
    assert {pick["char"] for pick in picks if pick["kind"] == "kanji"} == {"日"}
    assert {pick["id"] for pick in picks if pick["kind"] == "word"} == {first.id, second.id}

    picks = roll(client, 200, exclude=f"word:{first.id}")
    assert {pick["char"] for pick in picks if pick["kind"] == "kanji"} == set("明日")
    assert {pick["id"] for pick in picks if pick["kind"] == "word"} == {second.id}


def test_exclude_can_empty_one_side(session, client):
    add_kanji(session, "明")
    word, = add_words(session, "説明")
    assert roll(client, 30, exclude="kanji:明") == [{"kind": "word", "id": word.id, "surface": "説明"}] * 30
    assert roll(client, 30, exclude=f"word:{word.id}") == [{"kind": "kanji", "char": "明"}] * 30


def test_exclude_is_returned_when_it_is_the_only_one(session, client):
    add_kanji(session, "明")
    add_kanji(session, "勘", status="임시")
    assert roll(client, 5, exclude="kanji:明") == [{"kind": "kanji", "char": "明"}] * 5

    session.query(Kanji).delete()
    word, = add_words(session, "説明")
    add_words(session, "勘案", agent_done=False)
    assert roll(client, 5, exclude=f"word:{word.id}") == [{"kind": "word", "id": word.id, "surface": "説明"}] * 5


def test_nothing_to_roll_is_404(session, client):
    response = client.get("/api/random")
    assert (response.status_code, response.json()) == (404, NOTHING)

    add_kanji(session, "勘", status="임시")
    processing, = add_words(session, "勘案", agent_done=False)
    for exclude in (None, "kanji:勘", f"word:{processing.id}", "kanji:無", "word:999"):
        response = client.get("/api/random", params={"exclude": exclude} if exclude else None)
        assert (response.status_code, response.json()) == (404, NOTHING)


def test_exclude_beyond_integer_range(session, client):
    huge = "word:" + "9" * 23
    response = client.get("/api/random", params={"exclude": huge})
    assert (response.status_code, response.json()) == (404, NOTHING)

    add_kanji(session, "明")
    word, = add_words(session, "説明")
    picks = roll(client, 40, exclude=huge)
    assert {pick.get("char", pick.get("id")) for pick in picks} == {"明", word.id}
    # 앞에 0을 붙여도 같은 단어다.
    assert roll(client, 20, exclude=f"word:0{word.id}") == [{"kind": "kanji", "char": "明"}] * 20


@pytest.mark.parametrize("exclude", ["", "明", "kanji:", "kanji:明日", "word:", "word:abc", "word:-1", "memo:あく", "word:１"])
def test_invalid_exclude_is_400(client, exclude):
    response = client.get("/api/random", params={"exclude": exclude})
    assert response.status_code == 400
    assert response.json()["code"] == "invalid"

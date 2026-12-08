from collections import Counter

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, insert
from sqlalchemy.engine import URL

from test_admin import BACKEND_OPTIONS
from yomori.api.map import NODE_LIMIT
from yomori.config import get_settings
from yomori.jmdict.models import DictionaryBase
from yomori.kanjirel.models import DictKanjiSimilar
from yomori.main import create_app
from yomori.models import (
    Category, Kanji, KanjiReading, Word, WordCategory, WordGloss, WordKanji, WordRelation,
)


@pytest.fixture
def client(database):
    with TestClient(create_app(), backend_options=BACKEND_OPTIONS) as client:
        yield client


def put_similar(pairs) -> None:
    path = get_settings().dictionary_path
    engine = create_engine(URL.create("sqlite", database=str(path)))
    DictionaryBase.metadata.create_all(engine)
    with engine.begin() as connection:
        connection.execute(insert(DictKanjiSimilar), [
            {"char": char, "other": other, "source": "lookalike", "score": None} for char, other in pairs
        ])
    engine.dispose()


def make_word(session, surface, reading, chars, kanji, gloss=None, card_order=None):
    word = Word(surface=surface, reading=reading, source="책", agent_done=True)
    session.add(word)
    session.flush()
    for position, char in enumerate(chars, start=1):
        session.add(WordKanji(word=word, kanji=kanji[char], position=position,
                              card_order=card_order if position == 1 else None))
    if gloss:
        session.add(WordGloss(word=word, position=1, gloss=gloss, gloss_key=gloss, written_by="옮겨 적음"))
    return word


@pytest.fixture
def book(session):
    kanji = {
        char: Kanji(char=char, status="임시" if char == "晦" else "등록", meaning=meaning, book_id=str(index))
        for index, (char, meaning) in enumerate([
            ("明", "밝을 명"), ("名", "이름 명"), ("説", "말씀 설"), ("日", "날 일"), ("朝", "아침 조"),
            ("解", "풀 해"), ("門", "문 문"), ("晦", None),
        ], start=1)
    }
    session.add_all(kanji.values())
    session.flush()
    session.add_all([
        KanjiReading(kanji=kanji["明"], kind="음", reading="めい"),
        KanjiReading(kanji=kanji["名"], kind="음", reading="めい"),
        KanjiReading(kanji=kanji["説"], kind="음", reading="せつ"),
    ])
    words = {
        "説明": make_word(session, "説明", "せつめい", "説明", kanji, "설명", card_order=None),
        "明日": make_word(session, "明日", "あした", "明日", kanji, "내일", card_order=1),
        "明日2": make_word(session, "明日", "あす", "明日", kanji, "내일"),
        "明朝": make_word(session, "明朝", "みょうちょう", "明朝", kanji, "내일 아침", card_order=2),
        "解説": make_word(session, "解説", "かいせつ", "解説", kanji, "해설"),
        "小説": make_word(session, "説く", "とく", "説", kanji, "설명하다"),
        "晦日": make_word(session, "晦日", "みそか", "晦日", kanji, "그믐"),
    }
    session.add(WordRelation(word_a_id=min(words["説明"].id, words["解説"].id),
                             word_b_id=max(words["説明"].id, words["解説"].id), kind="유의", created_by="에이전트"))
    school, weather, time = Category(name="학교"), Category(name="날씨"), Category(name="시간")
    session.add_all([school, weather, time])
    session.flush()
    session.add_all([
        WordCategory(word=words["説明"], category=school, assigned_by="나"),
        WordCategory(word=words["解説"], category=school, assigned_by="에이전트"),
        WordCategory(word=words["明日"], category=time, assigned_by="나"),
        WordCategory(word=words["明朝"], category=time, assigned_by="나"),
        WordCategory(word=words["明朝"], category=weather, assigned_by="나"),
        WordCategory(word=words["晦日"], category=time, assigned_by="나"),
    ])
    session.commit()
    return kanji, words, {"학교": school, "날씨": weather, "시간": time}


def by_id(data):
    return {node["id"]: node for node in data["nodes"]}


def edge_set(data):
    return {(edge["a"], edge["b"], edge["kind"]) for edge in data["edges"]}


def linked(data, a, b, kind):
    return (a, b, kind) in edge_set(data) or (b, a, kind) in edge_set(data)


def test_kanji_view_of_kanji(book, client):
    kanji, words, _ = book
    put_similar([("門", "明")])
    data = client.get("/api/map", params={"view": "kanji", "kind": "kanji", "key": "明"}).json()
    nodes = by_id(data)
    assert data["view"] == "kanji" and data["center"] == "k:明" and data["hidden"] == 0
    assert nodes["k:明"] == {
        "id": "k:明", "kind": "kanji", "key": "明", "label": "明", "ring": 0, "focus": True,
        "gloss": "밝을 명", "status": "등록",
    }
    # 첫 고리는 카드의 순서다. 표기가 같은 明日 둘은 한 점이다.
    ring = [node for node in data["nodes"] if node["ring"] == 1]
    assert [node["label"] for node in ring] == ["明日", "明朝", "説明"]
    assert ring[0] == {
        "id": f"w:{words['明日'].id}", "kind": "word", "key": words["明日"].id, "label": "明日", "ring": 1,
        "focus": False, "reading": "あした・あす", "gloss": "내일", "ids": [words["明日"].id, words["明日2"].id],
    }
    # 둘째 고리: 음독이 같은 한자, 형태가 비슷한 한자, 그 뒤에 단어를 거쳐 이어진 한자.
    assert [node["id"] for node in data["nodes"] if node["ring"] == 2] == ["k:名", "k:門", "k:日", "k:朝", "k:説"]
    assert linked(data, "k:明", "k:名", "same_on")
    assert linked(data, "k:明", "k:門", "similar")
    assert linked(data, f"w:{words['説明'].id}", "k:説", "kanji_word")
    assert Counter(edge["kind"] for edge in data["edges"]) == {"kanji_word": 6, "same_on": 1, "similar": 1}


def test_kanji_view_of_word(book, client):
    _, words, _ = book
    data = client.get("/api/map", params={"view": "kanji", "kind": "word", "key": words["説明"].id}).json()
    nodes = by_id(data)
    center = f"w:{words['説明'].id}"
    assert data["center"] == center and nodes[center]["focus"] and nodes[center]["ring"] == 0
    # 첫 고리: 구성 한자와 관련 단어.
    assert {node["id"] for node in data["nodes"] if node["ring"] == 1} == {"k:説", "k:明", f"w:{words['解説'].id}"}
    assert linked(data, center, f"w:{words['解説'].id}", "유의")
    # 둘째 고리: 한자마다 그 한자를 쓰는 다른 단어. 解説은 이미 첫 고리에 있다.
    second = {node["label"] for node in data["nodes"] if node["ring"] == 2}
    assert second == {"説く", "明日", "明朝"}
    assert linked(data, "k:説", f"w:{words['解説'].id}", "kanji_word")
    assert linked(data, "k:明", f"w:{words['明日'].id}", "kanji_word")


def test_kanji_view_of_category(book, client):
    _, words, categories = book
    data = client.get("/api/map", params={"view": "kanji", "kind": "category", "key": categories["학교"].id}).json()
    center = f"c:{categories['학교'].id}"
    assert by_id(data)[center] == {
        "id": center, "kind": "category", "key": categories["학교"].id, "label": "학교", "ring": 0, "focus": True,
        "count": 2,
    }
    assert {node["label"] for node in data["nodes"] if node["ring"] == 1} == {"説明", "解説"}
    # 説은 두 단어가 함께 쓰므로 먼저다.
    assert [node["label"] for node in data["nodes"] if node["ring"] == 2][0] == "説"


def test_category_view_of_category(book, client):
    _, words, categories = book
    time = categories["시간"]
    data = client.get("/api/map", params={"view": "category", "kind": "category", "key": time.id}).json()
    nodes = by_id(data)
    assert data["center"] == f"c:{time.id}"
    assert nodes[f"c:{time.id}"]["focus"] and nodes[f"c:{time.id}"]["count"] == 3
    # 明朝가 날씨에도 들어 있어서 날씨가 이웃이다. 두 카테고리에 이어진다.
    assert nodes[f"c:{categories['날씨'].id}"]["ring"] == 1
    morning = f"w:{words['明朝'].id}"
    assert linked(data, f"c:{time.id}", morning, "category_word")
    assert linked(data, f"c:{categories['날씨'].id}", morning, "category_word")
    # 카테고리 관점에서는 표기가 같은 단어를 합치지 않는다.
    assert nodes[f"w:{words['明日'].id}"]["ids"] == [words["明日"].id]
    assert f"c:{categories['학교'].id}" not in nodes


def test_category_view_reaches_across_relations(book, client):
    _, words, categories = book
    session_words = words
    data = client.get("/api/map", params={"view": "category", "kind": "word", "key": session_words["説明"].id}).json()
    nodes = by_id(data)
    assert data["center"] == f"w:{words['説明'].id}"
    assert nodes[f"w:{words['説明'].id}"]["focus"]
    assert linked(data, f"w:{words['説明'].id}", f"w:{words['解説'].id}", "유의")


def test_category_view_of_kanji_and_empty(book, client):
    _, words, categories = book
    data = client.get("/api/map", params={"view": "category", "kind": "kanji", "key": "明"}).json()
    nodes = by_id(data)
    assert data["center"] == "k:明"
    # 明을 쓰는 단어가 든 카테고리가 가운데다. 그 단어들은 focus다.
    assert nodes[f"c:{categories['시간'].id}"]["focus"] and nodes[f"c:{categories['학교'].id}"]["focus"]
    assert nodes[f"w:{words['明朝'].id}"]["focus"] and not nodes[f"w:{words['晦日'].id}"]["focus"]
    # 카테고리에 든 단어가 없으면 빈 지도다.
    data = client.get("/api/map", params={"view": "category", "kind": "word", "key": words["小説"].id}).json()
    assert data == {"view": "category", "center": f"w:{words['小説'].id}", "nodes": [], "edges": [], "hidden": 0}


def test_limit_keeps_closest(session, client):
    big = Kanji(char="大", status="등록", meaning="큰 대", book_id="1")
    small = Kanji(char="小", status="등록", meaning="작을 소", book_id="2")
    session.add_all([big, small])
    session.flush()
    kanji = {"大": big, "小": small}
    for index in range(70):
        make_word(session, f"大{index:02d}", f"だい{index:02d}", "大", kanji, card_order=index)
    make_word(session, "大小", "だいしょう", "大小", kanji, card_order=99)
    session.commit()

    data = client.get("/api/map", params={"view": "kanji", "kind": "kanji", "key": "大"}).json()
    assert len(data["nodes"]) == NODE_LIMIT
    # 가운데와 첫 고리의 단어 59개(카드의 순서)가 남고, 나머지 단어 12개와 둘째 고리의 小는 센다.
    assert [node["label"] for node in data["nodes"][1:4]] == ["大00", "大01", "大02"]
    assert all(node["ring"] == 1 for node in data["nodes"][1:])
    assert data["hidden"] == 13
    # 보이지 않는 점으로 가는 선은 없다.
    ids = {node["id"] for node in data["nodes"]}
    assert all(edge["a"] in ids and edge["b"] in ids for edge in data["edges"])
    assert len(data["edges"]) == NODE_LIMIT - 1


def test_limit_counts_kanji_of_hidden_words(session, client):
    kanji = {char: Kanji(char=char, status="등록", book_id=str(index)) for index, char in enumerate("大小中", start=1)}
    session.add_all(kanji.values())
    session.flush()
    for index in range(59):
        make_word(session, f"大{index:02d}", f"だい{index:02d}", "大", kanji, card_order=index)
    # 넘쳐서 보이지 않는 단어 둘과 그 한자 둘
    make_word(session, "大小", "だいしょう", "大小", kanji, card_order=98)
    make_word(session, "大中", "だいちゅう", "大中", kanji, card_order=99)
    session.commit()
    data = client.get("/api/map", params={"view": "kanji", "kind": "kanji", "key": "大"}).json()
    assert len(data["nodes"]) == NODE_LIMIT and data["hidden"] == 4


def test_category_view_keeps_room_for_neighbors(session, client):
    big, other = Category(name="큰"), Category(name="이웃")
    session.add_all([big, other])
    session.flush()
    words = [Word(surface=f"語{index:02d}", reading=f"ご{index:02d}", source="책") for index in range(70)]
    session.add_all(words)
    session.flush()
    session.add_all(WordCategory(word=word, category=big, assigned_by="나") for word in words)
    # 이웃과 함께 든 단어 하나, 이웃에만 든 단어 다섯
    session.add(WordCategory(word=words[69], category=other, assigned_by="나"))
    alone = [Word(surface=f"隣{index}", reading=f"となり{index}", source="책") for index in range(5)]
    session.add_all(alone)
    session.flush()
    session.add_all(WordCategory(word=word, category=other, assigned_by="나") for word in alone)
    session.commit()
    data = client.get("/api/map", params={"view": "category", "kind": "category", "key": big.id}).json()
    nodes = by_id(data)
    assert len(data["nodes"]) == NODE_LIMIT
    assert f"c:{other.id}" in nodes
    # 이웃과 함께 든 단어가 가운데의 단어 가운데 먼저이고, 이웃에만 든 단어도 셋은 자리가 있다.
    assert f"w:{words[69].id}" in nodes
    assert sum(1 for word in alone if f"w:{word.id}" in nodes) == 3
    assert data["hidden"] == 70 + 5 + 2 - NODE_LIMIT


def test_word_view_does_not_repeat_a_surface(session, client):
    kanji = {char: Kanji(char=char, status="등록", book_id=str(index)) for index, char in enumerate("明日", start=1)}
    session.add_all(kanji.values())
    session.flush()
    center = make_word(session, "明朝", "みょうちょう", "明", kanji, card_order=5)
    first = make_word(session, "明日", "あす", "明日", kanji, card_order=1)
    second = make_word(session, "明日", "あした", "明日", kanji, card_order=2)
    # 관련 단어는 뒤의 읽기다. 같은 표기의 앞의 읽기가 둘째 고리에 또 나오지 않는다.
    session.add(WordRelation(word_a_id=min(center.id, second.id), word_b_id=max(center.id, second.id),
                             kind="유의", created_by="나"))
    session.commit()
    data = client.get("/api/map", params={"view": "kanji", "kind": "word", "key": center.id}).json()
    labels = [node["label"] for node in data["nodes"]]
    assert labels.count("明日") == 1
    assert by_id(data)[f"w:{second.id}"]["ids"] == [second.id, first.id]


def test_temporary_kanji(book, client):
    data = client.get("/api/map", params={"view": "kanji", "kind": "kanji", "key": "晦"}).json()
    assert by_id(data)["k:晦"]["status"] == "임시" and by_id(data)["k:晦"]["gloss"] is None
    assert [node["label"] for node in data["nodes"]] == ["晦", "晦日", "日"]


@pytest.mark.parametrize(("params", "status", "code"), [
    ({"view": "tree", "kind": "kanji", "key": "明"}, 400, "invalid"),
    ({"view": "kanji", "kind": "memo", "key": "x"}, 400, "invalid"),
    ({"view": "kanji", "kind": "kanji", "key": "明日"}, 400, "invalid"),
    ({"view": "kanji", "kind": "kanji", "key": "火"}, 404, "not_found"),
    ({"view": "kanji", "kind": "word", "key": "x"}, 400, "invalid"),
    ({"view": "kanji", "kind": "word", "key": "9999"}, 404, "not_found"),
    ({"view": "category", "kind": "category", "key": "abc"}, 400, "invalid"),
    ({"view": "category", "kind": "category", "key": "9999"}, 404, "not_found"),
    ({"view": "category", "kind": "category", "key": "+-1"}, 400, "invalid"),
    ({"view": "category", "kind": "category", "key": "99999999999999999999999"}, 404, "not_found"),
    ({"view": "kanji", "kind": "kanji"}, 400, "invalid"),
])
def test_errors(book, client, params, status, code):
    response = client.get("/api/map", params=params)
    assert (response.status_code, response.json()["code"]) == (status, code)

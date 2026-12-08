import pytest
from fastapi.testclient import TestClient

from test_admin import BACKEND_OPTIONS
from yomori.main import create_app
from yomori.models import Category, Kanji, KanjiReading, Word, WordCategory, WordGloss, WordKanji


@pytest.fixture
def client(database):
    with TestClient(create_app(), backend_options=BACKEND_OPTIONS, raise_server_exceptions=False) as client:
        yield client


def find(client, q):
    response = client.get("/api/search", params={"q": q})
    assert response.status_code == 200
    return response.json()


def chars(result):
    return [item["char"] for item in result["kanji"]]


def surfaces(result):
    return [item["surface"] for item in result["words"]]


def add_word(session, surface, reading, *glosses, **options):
    word = Word(surface=surface, reading=reading, source="책", agent_done=True, **options)
    session.add(word)
    session.add_all(
        WordGloss(word=word, position=index, gloss=gloss, gloss_key=gloss, written_by="옮겨 적음")
        for index, gloss in enumerate(glosses, 1)
    )
    return word


def test_search_shape(session, client):
    bright = Kanji(char="明", status="등록", book_id="0001", meaning="밝을 명")
    day = Kanji(char="日", status="임시")
    session.add_all([bright, day, KanjiReading(kanji=bright, kind="음", reading="めい")])
    first = add_word(session, "明日", "あした", "내일", "이튿날")
    second = add_word(session, "明日", "あす", "다음 날", needs_review=True)
    second.agent_done = False
    school = Category(name="내일의 학교")
    session.add(school)
    session.flush()
    session.add_all([
        WordKanji(word=first, kanji=bright, position=1),
        WordKanji(word=first, kanji=day, position=2),
        WordKanji(word=second, kanji=day, position=2),
        WordCategory(word=first, category=school, assigned_by="나"),
        WordCategory(word=second, category=school, assigned_by="에이전트"),
    ])
    session.commit()

    assert find(client, "  내일 ") == {
        "q": "내일",
        "kanji": [],
        "words": [{
            "surface": "明日",
            "readings": [{"id": first.id, "reading": "あした"}, {"id": second.id, "reading": "あす"}],
            "glosses": ["내일", "이튿날"],
            "kanji": [{"char": "明", "status": "등록"}, {"char": "日", "status": "임시"}],
            "needs_review": True,
            "processing": True,
        }],
        "categories": [{"id": school.id, "name": "내일의 학교", "word_count": 2}],
        "totals": {"kanji": 0, "words": 1, "categories": 1},
    }
    assert find(client, "明")["kanji"] == [{"char": "明", "status": "등록", "has_review": False}]
    assert find(client, "日")["kanji"] == [{"char": "日", "status": "임시", "has_review": True}]


def test_kanji_fields_and_order(session, client):
    exact_later = Kanji(char="命", status="등록", book_id="20", meaning="목숨 명")
    exact_first = Kanji(char="明", status="등록", book_id="3", meaning="밝을 명")
    prefix = Kanji(char="迷", status="등록", book_id="1", meaning="미혹할 미")
    middle = Kanji(char="姪", status="등록", book_id="2", meaning="조카 질")
    temporary = Kanji(char="鳴", status="임시", meaning="めい")
    session.add_all([exact_later, exact_first, prefix, middle, temporary])
    session.add_all([
        KanjiReading(kanji=exact_later, kind="음", reading="めい"),
        KanjiReading(kanji=exact_first, kind="음", reading="みょう"),
        KanjiReading(kanji=exact_first, kind="음", reading="めい"),
        KanjiReading(kanji=exact_first, kind="훈", surface="明かり", reading="あかり"),
        KanjiReading(kanji=prefix, kind="음", reading="めいろ"),
        KanjiReading(kanji=middle, kind="훈", surface="姪", reading="おめい"),
        # 임시 한자의 음과 훈은 상세에 나오지 않으므로 찾지도 않는다.
        KanjiReading(kanji=temporary, kind="음", reading="みょう"),
    ])
    session.commit()

    # 똑같은 것, 앞부분, 가운데의 차례이고 같은 급 안에서는 ID 순(임시는 맨 뒤)이다.
    assert chars(find(client, "めい")) == ["明", "命", "鳴", "迷", "姪"]
    assert chars(find(client, "밝을")) == ["明"]
    assert chars(find(client, "명")) == ["明", "命"]
    assert chars(find(client, "あかり")) == ["明"]
    assert chars(find(client, "明か")) == ["明"]
    assert chars(find(client, "みょう")) == ["明"]
    assert chars(find(client, "없는말")) == []


def test_word_fields_and_order(session, client):
    add_word(session, "証明書", "しょうめいしょ", "증명서")
    add_word(session, "説明", "せつめい", "설명")
    add_word(session, "名人", "めいじん", "명인")
    add_word(session, "命", "めい", "명령")
    add_word(session, "迷惑", "めいわく", "폐", "귀찮음")
    add_word(session, "めいめい", "めいめい", "각자")
    session.commit()

    # 급이 같으면 표기가 짧은 것부터, 그것도 같으면 먼저 넣은 것부터다.
    assert surfaces(find(client, "めい")) == ["命", "名人", "迷惑", "めいめい", "説明", "証明書"]
    assert surfaces(find(client, "説明")) == ["説明"]
    assert surfaces(find(client, "귀찮")) == ["迷惑"]
    assert surfaces(find(client, "명")) == ["命", "名人", "説明", "証明書"]
    assert find(client, "없는말")["totals"] == {"kanji": 0, "words": 0, "categories": 0}


def test_best_match_decides_the_rank(session, client):
    # 앞의 뜻은 가운데가, 뒤의 뜻은 앞부분이 맞는다. 잘 맞은 쪽이 급이 된다.
    add_word(session, "出掛ける", "でかける", "나가다", "가다")
    add_word(session, "出る", "でる", "나가다")
    # 첫 읽기는 가운데가, 둘째 읽기는 전부가 맞는다. 칸의 급은 둘째 읽기를 따른다.
    add_word(session, "明日", "のあす", "내일")
    add_word(session, "朝", "あすな", "아침")
    add_word(session, "明日", "あす", "내일")
    # 급과 길이가 같으면 칸의 첫 읽기를 먼저 넣은 쪽이 앞이다.
    add_word(session, "今日", "こんにち", "오늘날")
    add_word(session, "明日", "みょうにち", "명일")
    session.commit()

    assert surfaces(find(client, "가")) == ["出掛ける", "出る"]
    assert surfaces(find(client, "あす")) == ["明日", "朝"]
    assert surfaces(find(client, "にち")) == ["明日", "今日"]


def test_kana_are_folded(session, client):
    session.add(Kanji(char="明", status="등록", book_id="1", meaning="밝을 명"))
    session.flush()
    session.add(KanjiReading(kanji_id=1, kind="음", reading="メイ"))
    add_word(session, "メモ", "メモ", "메모")
    add_word(session, "サボる", "さぼる", "게으름 피우다")
    add_word(session, "明朝", "ミョウチョウ", "내일 아침")
    add_word(session, "眼鏡", "めがね", "안경")
    session.add_all([Category(name="カタカナ"), Category(name="ひらがな")])
    session.commit()

    assert surfaces(find(client, "めも")) == ["メモ"]
    assert surfaces(find(client, "サボ")) == ["サボる"]
    assert surfaces(find(client, "さぼ")) == ["サボる"]
    assert surfaces(find(client, "みょうちょう")) == ["明朝"]
    assert surfaces(find(client, "メガネ")) == ["眼鏡"]
    assert chars(find(client, "めい")) == ["明"]
    assert [item["name"] for item in find(client, "かたかな")["categories"]] == ["カタカナ"]
    assert [item["name"] for item in find(client, "ヒラ")["categories"]] == ["ひらがな"]
    # 답의 q는 받은 그대로다.
    assert find(client, "メモ")["q"] == "メモ"


def test_same_surface_is_one_cell(session, client):
    add_word(session, "今日", "こんにち", "오늘날")
    first = add_word(session, "明日", "あした", "내일")
    add_word(session, "明後日", "あさって", "모레")
    second = add_word(session, "明日", "あす", "내일")
    third = add_word(session, "明日", "みょうにち", "명일")
    session.commit()

    # 한쪽 읽기에만 맞아도 읽기를 모두 올리고, 칸의 급은 가장 잘 맞은 읽기를 따른다.
    result = find(client, "あす")
    assert result["totals"]["words"] == 1
    assert result["words"][0]["readings"] == [
        {"id": first.id, "reading": "あした"},
        {"id": second.id, "reading": "あす"},
        {"id": third.id, "reading": "みょうにち"},
    ]
    assert result["words"][0]["glosses"] == ["내일"]

    result = find(client, "あ")
    assert surfaces(result) == ["明日", "明後日"]
    assert result["totals"]["words"] == 2
    assert surfaces(find(client, "にち")) == ["今日", "明日"]


def test_groups_are_cut_at_100(session, client):
    session.add_all(
        Kanji(char=chr(0x4E00 + index), status="등록", book_id=str(index), meaning="같은 뜻")
        for index in range(105)
    )
    session.add_all(Category(name=f"같은 이름 {index:03}") for index in range(101))
    for index in range(103):
        add_word(session, "同" + chr(0x4E00 + index), "おなじ" + chr(0x3041 + index), "같은 뜻")
    add_word(session, "同一", "べつのよみ", "같은 뜻")
    session.commit()

    result = find(client, "같은")
    assert result["totals"] == {"kanji": 105, "words": 103, "categories": 101}
    assert chars(result) == [chr(0x4E00 + index) for index in range(100)]
    assert surfaces(result) == ["同" + chr(0x4E00 + index) for index in range(100)]
    assert len(result["words"][0]["readings"]) == 2
    assert [item["name"] for item in result["categories"]] == [f"같은 이름 {index:03}" for index in range(100)]


def test_category_order(session, client):
    session.add_all([Category(name="중학교"), Category(name="학교생활"), Category(name="학교"), Category(name="가학교")])
    session.commit()

    result = find(client, "학교")
    assert [item["name"] for item in result["categories"]] == ["학교", "학교생활", "가학교", "중학교"]
    assert all(item["word_count"] == 0 for item in result["categories"])


@pytest.mark.parametrize("params", [{}, {"q": ""}, {"q": " 　 "}])
def test_empty_query_is_invalid(client, params):
    response = client.get("/api/search", params=params)
    assert response.status_code == 400
    assert response.json() == {"code": "invalid", "message": "검색어가 비어 있다"}


def test_unexpected_error_has_the_error_shape(client, monkeypatch):
    def broken(*_args):
        raise RuntimeError("예기치 않은 오류")

    monkeypatch.setattr("yomori.api.search.word_cards", broken)
    response = client.get("/api/search", params={"q": "明"})
    assert response.status_code == 500
    assert response.json() == {"code": "server_error", "message": "서버에서 오류가 났다"}
    # 다른 오류의 모양은 그대로다.
    assert client.get("/api/kanji/明").json()["code"] == "not_found"
    assert client.get("/admin").status_code == 200

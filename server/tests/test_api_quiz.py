import random
import re

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from test_admin import BACKEND_OPTIONS
from test_sample import run_sample
from yomori.api import quiz as quiz_api
from yomori.api.quiz_readings import Edit, edits, kanji_spans, wrong_readings
from yomori.jmdict.models import DictForm, DictionaryBase
from yomori.main import create_app
from yomori.models import Category, Kanji, Word, WordCategory, WordGloss, WordKanji


@pytest.fixture
def client(database, monkeypatch):
    monkeypatch.setattr(quiz_api, "rng", random.Random(12))
    with TestClient(create_app(), backend_options=BACKEND_OPTIONS) as client:
        yield client


def ask(client, kind="reading", **body):
    response = client.post("/api/quiz", json={"type": kind, **body})
    assert response.status_code == 200, response.text
    return response.json()


def ask_all(client, kind="reading", **body):
    """남은 것이 없을 때까지 받는다."""
    questions, exclude = [], []
    while True:
        batch = ask(client, kind, exclude=exclude, **body)
        questions += batch["questions"]
        exclude += [question["word_id"] for question in batch["questions"]]
        if not batch["remaining"]:
            return questions


def add_word(session, surface, reading, glosses=("뜻",), *, kinds="음독", categories=(), **options):
    word = Word(surface=surface, reading=reading, source="책", **{"agent_done": True} | options)
    session.add(word)
    for position, gloss in enumerate(glosses, 1):
        session.add(WordGloss(word=word, position=position, gloss=gloss, written_by="옮겨 적음"))
    position = 0
    for char in surface:
        if "一" <= char <= "鿿":
            position += 1
            kanji = session.scalar(select(Kanji).where(Kanji.char == char)) or Kanji(char=char, status="등록")
            session.add(WordKanji(word=word, kanji=kanji, position=position, reading_type=kinds))
            session.flush()
    for category in categories:
        session.add(WordCategory(word=word, category=category, assigned_by="나"))
    session.commit()
    return word


def add_category(session, name):
    category = Category(name=name)
    session.add(category)
    session.commit()
    return category


def test_sample_reading_and_meaning(session, client):
    assert run_sample().returncode == 0
    words = {word.id: word for word in session.scalars(select(Word))}
    glosses = {
        id: [gloss.gloss for gloss in session.scalars(
            select(WordGloss).where(WordGloss.word_id == id).order_by(WordGloss.position)
        )]
        for id in words
    }
    hidden = {id for id, word in words.items() if not word.agent_done or word.needs_review}
    assert {words[id].surface for id in hidden} == {"勘案", "明朝"}

    for kind in ("reading", "meaning"):
        first = ask(client, kind)
        assert len(first["questions"]) == 10
        questions = ask_all(client, kind)
        assert len(questions) == first["remaining"] + 10
        ids = [question["word_id"] for question in questions]
        assert len(set(ids)) == len(ids)
        assert not hidden & set(ids)
        for question in questions:
            word = words[question["word_id"]]
            assert set(question) == {"word_id", "surface", "reading", "glosses", "options", "answer"}
            assert (question["surface"], question["reading"]) == (word.surface, word.reading)
            assert question["glosses"] == glosses[word.id]
            assert len(question["options"]) == len(set(question["options"])) == 4
            right = word.reading if kind == "reading" else ", ".join(glosses[word.id])
            assert question["options"][question["answer"]] == right
            assert question["options"].count(right) == 1

    readings = {question["surface"] for question in ask_all(client, "reading")}
    # 가나만으로 된 단어는 읽기 맞히기에 나오지 않는다.
    assert "工場" in readings and not readings & {"とっくに", "すでに", "もう"}
    meanings = {question["surface"] for question in ask_all(client, "meaning")}
    assert {"とっくに", "すでに", "もう", "工場"} <= meanings


def test_reading_options_are_two_changes_combined():
    wrong = wrong_readings("工場", "こうじょう", True, set(), random.Random(1))
    assert len(set(wrong)) == 3 and "こうじょう" not in wrong
    singles = {
        "ごうじょう", "こじょう", "こうしょう", "こうじょ", "こっうじょう",
    }
    # 둘은 한 곳만, 하나는 그 두 곳을 다 바꾼 것이다.
    assert len(singles & set(wrong)) == 2
    made = {
        edit.text or "빼기": edit.kind
        for edit in edits("工場", "こうじょう", True)
    }
    assert made == {"ご": "탁음", "빼기": "장음", "し": "탁음"}


def test_reading_changes():
    def changed(surface, reading, on_only=True):
        return {
            reading[:edit.start] + edit.text + reading[edit.end:]
            for edit in edits(surface, reading, on_only)
        }

    # 탁음을 붙이고 떼며, 장음을 넣고 빼며, 촉음을 넣고 뺀다.
    assert changed("旅行", "りょこう") == {"りょうこう", "りょっこう", "りょごう", "りょこ"}
    # っ의 뒤는 흐리지 않는다.
    assert changed("結果", "けっか") == {"げっか", "けか", "けつか"}
    assert changed("発見", "はつけん") >= {"はっけん", "ばつけん"}
    # ぱ행은 っ이나 ん 뒤에서만 만든다.
    assert changed("一般", "いっぱん") == {"いっはん", "いぱん", "いつぱん"}
    assert "しんぱい" in changed("心配", "しんはい") and "ぱん" not in changed("班", "はん")
    # 음의 끝(こく의 く)은 흐리지 않고, 그 앞뒤에 넣지 않는다.
    assert changed("外国", "がいこく") == {"かいこく", "がいごく"}
    # 훈으로 읽는 단어에는 넣지 않는다.
    assert changed("弦", "つる", False) == set()
    assert changed("筆", "ふで", False) == {"ぶで", "ふて"}


def test_reading_options_stay_japanese():
    rng = random.Random(4)
    # 두 곳을 함께 바꿔도 っ 뒤의 탁음이나 っ, ん이 없는 ぱ행은 나오지 않는다.
    for surface, reading in (("欠点", "けってん"), ("発見", "はつけん"), ("抜本的", "ばっぽんてき"), ("実際", "じっさい")):
        for _ in range(40):
            for wrong in wrong_readings(surface, reading, True, set(), rng) or []:
                assert not re.search("っ[がぎぐげござじずぜぞだぢづでどばびぶべぼ]", wrong), wrong
                assert not re.search("(?<![っん])[ぱぴぷぺぽ]", wrong), wrong
    # 一般은 っ을 빼면 ぱ가 홀로 남는다. 바꿀 곳이 모자라 내지 못한다.
    assert wrong_readings("一般", "いっぱん", True, set(), rng) is None
    # 送り仮名 바로 뒤의 글자는 앞 음의 끝이 아니다. 決(き)를 흐릴 수 있다.
    assert Edit("탁음", 2, 3, "ぎ") in edits("取り決め", "とりきめ", False)


def test_reading_keeps_okurigana():
    assert kanji_spans("引き出す", "ひきだす") == [(0, 1), (2, 3)]
    assert kanji_spans("お守り", "おまもり") == [(1, 3)]
    assert kanji_spans("工場", "こうじょう") == [(0, 5)]
    # 表記의 가나는 바꾸지 않는다. 出(だ)만 바뀐다.
    changes = {(edit.start, edit.text) for edit in edits("引き出す", "ひきだす", False)}
    assert changes == {(0, "び"), (2, "た")}


def test_reading_skips_words_without_three_options(session, client):
    add_word(session, "工場", "こうじょう")
    add_word(session, "会話", "かいわ")  # か → が 하나뿐이다
    add_word(session, "胃", "い")
    add_word(session, "もう", "もう", kinds="훈독")
    batch = ask(client)
    assert [question["surface"] for question in batch["questions"]] == ["工場"]
    assert batch["remaining"] == 0


def test_reading_never_offers_another_reading_of_the_surface(session, client):
    # 훈으로 읽는다고 해 두면 바꿀 곳이 げ와 ざ 둘뿐이다.
    add_word(session, "下山", "げざん", kinds="훈독")
    question, = ask(client)["questions"]
    assert sorted(question["options"]) == ["けさん", "けざん", "げさん", "げざん"]
    # 그 표기의 다른 읽기가 단어장에 있으면 오답으로 쓸 수 없다. 남는 곳이 하나라 내지 못한다.
    add_word(session, "下山", "げさん", agent_done=False, kinds="훈독")
    assert ask(client) == {"questions": [], "remaining": 0}


def test_reading_never_offers_a_dictionary_reading(session, client, tmp_path):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    add_word(session, "下山", "げざん", kinds="훈독")
    add_word(session, "工場", "こうじょう")
    engine = create_engine(f"sqlite:///{tmp_path / 'data' / 'jmdict.sqlite3'}")
    DictionaryBase.metadata.create_all(engine)
    with Session(engine) as dictionary:
        dictionary.add_all([
            DictForm(surface="下山", reading="げさん", common=True, entry_id="1", is_kanji=True),
            DictForm(surface="工場", reading="こうば", common=True, entry_id="2", is_kanji=True),
            DictForm(surface="工場", reading="コウジョ", common=False, entry_id="2", is_kanji=True),
        ])
        dictionary.commit()
    engine.dispose()

    for _ in range(30):
        batch = ask(client)
        assert [question["surface"] for question in batch["questions"]] == ["工場"]
        assert "こうじょ" not in batch["questions"][0]["options"]


def test_exclude_count_and_remaining(session, client):
    words = [add_word(session, surface, reading) for surface, reading in (
        ("工場", "こうじょう"), ("旅行", "りょこう"), ("結果", "けっか"), ("学校", "がっこう"),
        ("交番", "こうばん"), ("地球", "ちきゅう"), ("受験", "じゅけん"),
    )]
    ids = {word.id for word in words}

    first = ask(client, count=3)
    picked = [question["word_id"] for question in first["questions"]]
    assert len(set(picked)) == 3 and first["remaining"] == 4
    second = ask(client, exclude=picked)
    rest = {question["word_id"] for question in second["questions"]}
    assert rest == ids - set(picked) and second["remaining"] == 0
    # 모두 냈으면 줄 것이 없다. exclude를 비우면 처음부터 다시 낸다.
    assert ask(client, exclude=sorted(ids)) == {"questions": [], "remaining": 0}
    assert len(ask(client, exclude=[])["questions"]) == 7
    # 없는 id를 빼 달라고 해도 된다.
    assert ask(client, exclude=[10**30, 999])["remaining"] == 0
    # 문제의 순서는 받을 때마다 섞인다.
    orders = {tuple(question["word_id"] for question in ask(client)["questions"]) for _ in range(5)}
    assert len(orders) > 1


def test_category_scope(session, client):
    school, empty, kana = (add_category(session, name) for name in ("학교", "빈 것", "가나"))
    inside = [
        add_word(session, "学校", "がっこう", ("학교",), categories=[school]),
        add_word(session, "学生", "がくせい", ("학생",), categories=[school]),
        add_word(session, "受験", "じゅけん", ("수험",), categories=[school]),
        add_word(session, "教室", "きょうしつ", ("교실",), categories=[school]),
    ]
    add_word(session, "処理中", "しょりちゅう", ("처리 중",), categories=[school], agent_done=False)
    add_word(session, "確認", "かくにん", ("확인",), categories=[school], needs_review=True)
    add_word(session, "もう", "もう", ("이제", "벌써"), kinds="훈독", categories=[kana])
    for surface, reading in (("工場", "こうじょう"), ("旅行", "りょこう"), ("結果", "けっか")):
        add_word(session, surface, reading, (surface + "의 뜻",))

    for kind in ("reading", "meaning"):
        batch = ask(client, kind, category_id=school.id)
        assert {question["word_id"] for question in batch["questions"]} == {word.id for word in inside}
        assert batch["remaining"] == 0
        assert ask(client, kind, category_id=empty.id) == {"questions": [], "remaining": 0}
    # 읽기 맞히기에서 가나 단어뿐인 카테고리에는 낼 것이 없다.
    assert ask(client, "reading", category_id=kana.id) == {"questions": [], "remaining": 0}
    assert [question["surface"] for question in ask(client, "meaning", category_id=kana.id)["questions"]] == ["もう"]

    missing = client.post("/api/quiz", json={"type": "reading", "category_id": 999})
    assert (missing.status_code, missing.json()) == (404, {"code": "not_found", "message": "그런 카테고리가 없다"})
    assert client.post("/api/quiz", json={"type": "reading", "category_id": 10**30}).status_code == 404


def test_meaning_options(session, client):
    school, other = add_category(session, "학교"), add_category(session, "그 밖")
    target = add_word(session, "説明", "せつめい", ("설명", "해명"), categories=[school, other])
    same = {
        add_word(session, surface, "よみ", glosses, categories=[school]).id: ", ".join(glosses)
        for surface, glosses in (("学生", ("학생",)), ("先生", ("선생",)), ("教室", ("교실",)), ("黒板", ("칠판",)))
    }
    # 뜻이 겹치는 단어, 표기가 같은 단어, 처리 중인 단어의 뜻은 오답으로 쓰지 않는다.
    add_word(session, "解説", "かいせつ", ("해설", "설명"), categories=[school])
    add_word(session, "説明", "ときあかし", ("풀이",), categories=[school])
    add_word(session, "処理", "しょり", ("처리 중인 뜻",), categories=[school], agent_done=False)
    for index in range(20):
        add_word(session, f"他{index}", "よみ", (f"다른 뜻 {index}",))

    for _ in range(20):
        batch = ask(client, "meaning", category_id=other.id)
        question, = batch["questions"]
        assert question["word_id"] == target.id and question["glosses"] == ["설명", "해명"]
        assert question["options"][question["answer"]] == "설명, 해명"
        wrong = set(question["options"]) - {"설명, 해명"}
        # 같은 카테고리의 단어가 넷이면 오답 셋은 모두 거기서 나온다.
        assert len(wrong) == 3 and wrong <= set(same.values())


def test_meaning_falls_back_to_any_word_and_skips_when_short(session, client):
    school = add_category(session, "학교")
    target = add_word(session, "説明", "せつめい", ("설명",), categories=[school])
    add_word(session, "学生", "がくせい", ("학생",), categories=[school])
    add_word(session, "同じ", "おなじ", ("학생",))  # 뜻이 같은 보기는 한 번만 쓴다
    add_word(session, "工場", "こうじょう", ("공장",))
    # 정답과 다른 뜻이 둘뿐이면 내지 못한다.
    assert ask(client, "meaning", category_id=school.id)["questions"] == []
    add_word(session, "旅行", "りょこう", ("여행",))
    batch = ask(client, "meaning", category_id=school.id, exclude=[target.id + 1])
    question, = batch["questions"]
    assert question["word_id"] == target.id
    assert sorted(question["options"]) == sorted(["설명", "학생", "공장", "여행"])
    # 뜻이 없는 단어는 뜻 맞히기에 내지 않는다.
    blank = add_word(session, "空白", "くうはく", ())
    assert blank.id not in {question["word_id"] for question in ask_all(client, "meaning")}


@pytest.mark.parametrize("body", [
    None, [], "reading", {}, {"type": "speaking"}, {"type": "reading", "category_id": "3"},
    {"type": "reading", "category_id": True}, {"type": "reading", "exclude": "1,2"},
    {"type": "reading", "exclude": [1, "2"]}, {"type": "reading", "exclude": ""},
    {"type": "reading", "exclude": 0}, {"type": "reading", "exclude": False}, {"type": "reading", "exclude": {}}, {"type": "reading", "exclude": [1.5]},
    {"type": "reading", "count": 0}, {"type": "reading", "count": 101}, {"type": "reading", "count": "10"},
    {"type": "meaning", "count": None},
])
def test_invalid_requests(client, body):
    response = client.post("/api/quiz", json=body)
    assert response.status_code == 400
    assert response.json()["code"] == "invalid"


def test_empty_wordbook(client):
    assert ask(client, "reading") == {"questions": [], "remaining": 0}
    assert ask(client, "meaning", exclude=None) == {"questions": [], "remaining": 0}

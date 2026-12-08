"""표기 맞히기, 같은 카테고리, 동의어, 반의어와 틀린 문제의 이력."""
import random

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from test_admin import BACKEND_OPTIONS
from test_api_quiz import add_category, add_word, ask, ask_all
from test_sample import run_sample
from yomori.api import quiz as quiz_api
from yomori.api.quiz_words import frame, one_apart, pos_class, shared_end, skeleton
from yomori.jmdict.models import DictForm, DictionaryBase
from yomori.main import create_app
from yomori.models import Memo, MemoLink, QuizMiss, Word, WordCategory, WordGloss, WordRelation

WORD_TYPES = ("surface", "category", "synonym", "antonym")


@pytest.fixture
def client(database, monkeypatch):
    monkeypatch.setattr(quiz_api, "rng", random.Random(16))
    with TestClient(create_app(), backend_options=BACKEND_OPTIONS) as client:
        yield client


def relate(session, one, other, kind):
    session.add(WordRelation(word_a=one, word_b=other, kind=kind, created_by="에이전트"))
    session.commit()


def options_of(question):
    answer = question["options"][question["answer"]]
    return answer, [option for option in question["options"] if option != answer]


def repeat(client, kind, times=20, **body):
    """같은 조건으로 여러 번 받은 문제들."""
    return [question for _ in range(times) for question in ask(client, kind, **body)["questions"]]


def test_helpers():
    assert skeleton("こうじょう") == skeleton("こうしょう") == skeleton("こしょう") == "こしょ"
    assert skeleton("いっぱん") == "いはん" and skeleton("がっこう") == "かこ"
    assert one_apart("こうしょう", "こうじょう") and one_apart("こうしょう", "こしょう") and one_apart("くち", "むくち")
    assert not one_apart("しげん", "げざん") and not one_apart("こう", "こう") and not one_apart("かき", "きか")
    assert shared_end("しきょ", "じょきょ") == 2 and shared_end("ばいか", "ばいがく") == 2 and shared_end("ぶんし", "りきし") == 1
    assert frame("堅い").fullmatch("かたい") and not frame("語る").fullmatch("かたい")
    assert frame("取り締まる").fullmatch("とりしまる") and frame("ご飯").fullmatch("ごさん") and frame("時々").fullmatch("ときどき")
    assert pos_class("명사, する동사, 타동사") == "する명사" and pos_class("동사, 자동사") == "동사"
    assert pos_class("な형용사, 명사") == "な형용사" and pos_class("명사, の형용사") == "명사"
    assert pos_class("부사") == "부사" and pos_class(None) is None and pos_class("") is None


def test_sample_word_types(session, client):
    """예시 자료의 모든 문제. 보기 넷이 겹치지 않고 정답이 하나이며 정답과 같은 뜻으로 볼 수 있는 오답이 없다."""
    assert run_sample().returncode == 0
    words = {word.id: word for word in session.scalars(select(Word))}
    by_surface: dict[str, list[Word]] = {}
    for word in words.values():
        by_surface.setdefault(word.surface, []).append(word)
    keys: dict[int, set[str]] = {}
    for gloss in session.scalars(select(WordGloss)):
        keys.setdefault(gloss.word_id, set()).add(gloss.gloss_key)
    categories: dict[int, set[int]] = {}
    for link in session.scalars(select(WordCategory)):
        categories.setdefault(link.word_id, set()).add(link.category_id)
    related: dict[int, dict[int, str]] = {}
    for relation in session.scalars(select(WordRelation)):
        related.setdefault(relation.word_a_id, {})[relation.word_b_id] = relation.kind
        related.setdefault(relation.word_b_id, {})[relation.word_a_id] = relation.kind
    hidden = {id for id, word in words.items() if not word.agent_done or word.needs_review}
    kinds = {"synonym": {"동의", "유의"}, "antonym": {"반의"}}

    counts = client.get("/api/quiz/types").json()["askable"]
    assert set(counts) == {
        "reading", "meaning", *WORD_TYPES, "kanji", "blank", "underline", "listening", "arrange", "pattern",
    }
    # 예시 자료에는 예문과 사전과 표현이 없다.
    assert all(counts[kind] > 0 for kind in counts if kind not in {"kanji", "blank", "underline", "arrange", "pattern"})
    for kind in WORD_TYPES:
        questions = [question for _ in range(8) for question in ask_all(client, kind)]
        assert len({question["word_id"] for question in questions}) == counts[kind]
        for question in questions:
            word = words[question["word_id"]]
            assert word.id not in hidden
            assert (question["surface"], question["reading"]) == (word.surface, word.reading)
            assert len(question["options"]) == 4 and len(set(question["options"])) == 4
            answer, wrong = options_of(question)
            # 보기는 모두 처리가 끝나고 확인 필요가 아닌 단어의 표기다.
            for option in question["options"]:
                assert any(other.id not in hidden for other in by_surface[option]), option
            mine = keys.get(word.id, set())
            for option in wrong:
                for other in by_surface[option]:
                    if kind == "surface":
                        assert not (other.reading == word.reading and keys.get(other.id, set()) & mine), option
                    else:
                        assert option != word.surface
                        assert not keys.get(other.id, set()) & mine, option
                        assert other.id not in related.get(word.id, {}), option
                    if kind == "category":
                        assert not categories.get(other.id, set()) & categories[word.id], option
            if kind == "surface":
                assert answer == word.surface and set(question) == {
                    "word_id", "surface", "reading", "glosses", "options", "answer",
                }
                continue
            pair = words[question["answer_word"]["word_id"]]
            assert question["answer_word"] == {
                "word_id": pair.id, "surface": answer, "reading": pair.reading,
                "glosses": [gloss.gloss for gloss in session.scalars(
                    select(WordGloss).where(WordGloss.word_id == pair.id).order_by(WordGloss.position)
                )],
            }
            assert pair.id not in hidden and pair.surface != word.surface
            if kind == "category":
                assert categories[pair.id] & categories[word.id] and question["note"]
            else:
                assert related[word.id][pair.id] in kinds[kind] and "note" not in question
                for option in wrong:
                    assert all(other.id not in related.get(pair.id, {}) for other in by_surface[option]), option


def test_surface_uses_same_and_similar_readings(session, client):
    target = add_word(session, "交渉", "こうしょう", ("교섭",))
    add_word(session, "高尚", "こうしょう", ("고상",))
    add_word(session, "工場", "こうじょう", ("공장",))
    add_word(session, "故障", "こしょう", ("고장",))
    add_word(session, "考証", "こうしょう", ("고증",))
    add_word(session, "旅行", "りょこう", ("여행",))
    seen = set()
    for question in repeat(client, "surface", exclude=[word_id for word_id in range(2, 20)]):
        assert question["word_id"] == target.id and question["glosses"] == ["교섭"]
        answer, wrong = options_of(question)
        assert answer == "交渉" and "旅行" not in wrong
        # 읽기가 같은 표기 둘을 먼저 쓰고, 남은 하나를 탁음이나 장음만 다른 표기에서 고른다.
        assert {"高尚", "考証"} <= set(wrong) and set(wrong) <= {"高尚", "考証", "工場", "故障"}
        seen.update(wrong)
    assert seen == {"高尚", "考証", "工場", "故障"}


def test_surface_never_offers_another_spelling_of_the_word(session, client, tmp_path):
    """뜻이 겹치는 표기, 관계로 이어진 표기, 같은 메모가 다루는 표기, 사전에서 같은 표제어인 표기는 오답이 아니다."""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    target = add_word(session, "堅い", "かたい", ("단단하다",), kinds="훈독")
    overlap = add_word(session, "硬い", "かたい", ("딱딱하다", "단단하다"), kinds="훈독")
    related = add_word(session, "固い", "かたい", ("굳다",), kinds="훈독")
    in_memo = add_word(session, "難い", "かたい", ("어렵다",), kinds="훈독")
    same_entry = add_word(session, "緊い", "かたい", ("팽팽하다",), kinds="훈독")
    reads_so = add_word(session, "過多い", "かたおい", ("지나치다",), kinds="훈독")
    relate(session, target, related, "유의")
    memo = Memo(slug="かたい", original="堅い 難い")
    session.add_all([memo, MemoLink(memo=memo, word=target, linked_by="다루는 것"),
                     MemoLink(memo=memo, word=in_memo, linked_by="다루는 것")])
    session.commit()
    fine = [add_word(session, surface, "かたい", (gloss,), kinds="훈독") for surface, gloss in (
        ("型い", "틀"), ("肩い", "어깨"), ("片い", "조각"), ("方い", "쪽"),
    )]
    # 가나의 틀이 읽기와 맞지 않는 표기는 읽기만 보고 버릴 수 있으므로 쓰지 않는다.
    add_word(session, "語る", "かたる", ("말하다",), kinds="훈독")

    dictionary = create_engine(f"sqlite:///{tmp_path / 'data' / 'jmdict.sqlite3'}")
    DictionaryBase.metadata.create_all(dictionary)
    with Session(dictionary) as forms:
        forms.add_all([
            DictForm(surface="堅い", reading="かたい", common=True, entry_id="1", is_kanji=True),
            DictForm(surface="緊い", reading="かたい", common=False, entry_id="1", is_kanji=True),
            DictForm(surface="型い", reading="かたい", common=False, entry_id="2", is_kanji=True),
            # 단어장에는 かたおい로만 적혀 있지만 사전은 かたい로도 읽는다.
            DictForm(surface="過多い", reading="かたい", common=False, entry_id="3", is_kanji=True),
        ])
        forms.commit()
    dictionary.dispose()

    barred = {word.surface for word in (overlap, related, in_memo, same_entry, reads_so)} | {"語る"}
    seen = set()
    for question in repeat(client, "surface", times=30, exclude=[word.id for word in session.scalars(select(Word)) if word.id != target.id]):
        answer, wrong = options_of(question)
        assert answer == "堅い" and not set(wrong) & barred
        seen.update(wrong)
    assert seen == {word.surface for word in fine}


def test_surface_skips_kana_words_and_words_without_three_options(session, client):
    add_word(session, "もう", "もう", ("이제",), kinds="훈독")
    alone = add_word(session, "交渉", "こうしょう", ("교섭",))
    add_word(session, "高尚", "こうしょう", ("고상",))
    add_word(session, "工場", "こうじょう", ("공장",))
    assert ask(client, "surface") == {"questions": [], "remaining": 0}
    add_word(session, "故障", "こしょう", ("고장",))
    asked = {question["surface"] for question in ask_all(client, "surface")}
    assert asked == {"交渉", "高尚", "工場", "故障"}
    # 처리 중인 단어와 확인 필요인 단어는 문제로도 오답으로도 쓰지 않는다.
    add_word(session, "考証", "こうしょう", ("고증",), agent_done=False)
    add_word(session, "公称", "こうしょう", ("공칭",), needs_review=True)
    for question in repeat(client, "surface", times=10):
        assert not {"考証", "公称"} & set(question["options"])
    assert ask(client, "surface", exclude=[alone.id])["remaining"] == 0


def test_surface_shares_a_kanji_when_readings_run_short(session, client):
    target = add_word(session, "死去", "しきょ", ("사거",))
    for surface, reading in (("消去", "しょうきょ"), ("除去", "じょきょ"), ("撤去", "てっきょ")):
        add_word(session, surface, reading, (surface,))
    # 글자 수가 다르거나 읽기의 끝이 한 글자만 같은 것은 쓰지 않는다.
    add_word(session, "去年", "きょねん", ("작년",))
    add_word(session, "死者", "ししゃ", ("사자",))
    add_word(session, "逃げ去る", "にげさる", ("달아나다",), kinds="훈독")
    question, = ask(client, "surface", exclude=[word.id for word in session.scalars(select(Word)) if word.id != target.id])["questions"]
    assert sorted(options_of(question)[1]) == sorted(["消去", "除去", "撤去"])


def test_category_options(session, client):
    school, job, food = (add_category(session, name) for name in ("학교", "직업", "식사"))
    target = add_word(session, "学生", "がくせい", ("학생",), categories=[school], pos="명사")
    add_word(session, "校長", "こうちょう", ("교장",), categories=[school, job], pos="명사")
    add_word(session, "卒業", "そつぎょう", ("졸업",), categories=[school], pos="명사, する동사")
    add_word(session, "学生", "がくしょう", ("학승",), categories=[school], pos="명사")  # 표기가 같으면 정답이 아니다
    for surface in ("医者", "画家", "大工"):
        add_word(session, surface, "よみ", (surface,), categories=[job], pos="명사")
    add_word(session, "給食", "きゅうしょく", ("급식",), categories=[food], pos="명사, する동사")
    add_word(session, "生徒", "せいと", ("학생",), categories=[job], pos="명사")  # 뜻이 겹친다
    add_word(session, "処理", "しょり", ("처리",), categories=[school], agent_done=False)
    add_word(session, "無関係", "むかんけい", ("무관계",), pos="명사")

    answers = set()
    for question in repeat(client, "category", times=30, category_id=school.id, exclude=[target.id + 1, target.id + 2, target.id + 3]):
        assert question["word_id"] == target.id
        answer, wrong = options_of(question)
        answers.add(answer)
        assert question["note"] == "학교" and question["answer_word"]["surface"] == answer
        assert not {"学生", "生徒", "処理", "校長", "卒業"} & set(wrong)
        if answer == "校長":
            # 정답과 품사가 같고 카테고리가 붙은 단어를 먼저 쓴다.
            assert set(wrong) == {"医者", "画家", "大工"}
        else:
            assert "給食" in wrong and "無関係" not in wrong
    assert answers == {"校長", "卒業"}
    # 범위는 문제의 단어에만 건다. 校長은 두 카테고리와 겹치지 않는 오답이 둘뿐이라 내지 못한다.
    by_job = repeat(client, "category", times=10, category_id=job.id)
    assert {question["surface"] for question in by_job} == {"医者", "画家", "大工", "生徒"}
    assert {question["note"] for question in by_job} == {"직업"}
    # 두 카테고리가 함께 겹치면 둘 다 적는다.
    add_word(session, "教頭", "きょうとう", ("교감",), categories=[school, job], pos="명사")
    add_word(session, "旅行", "りょこう", ("여행",), pos="명사")
    notes = {question["note"] for question in repeat(client, "category", times=20) if question["surface"] == "教頭"}
    assert "직업, 학교" in notes and notes <= {"직업, 학교", "학교", "직업"}


def test_category_falls_back_to_words_without_category_and_skips_when_alone(session, client):
    school, food = add_category(session, "학교"), add_category(session, "식사")
    add_word(session, "給食", "きゅうしょく", ("급식",), categories=[food])
    one = add_word(session, "学生", "がくせい", ("학생",), categories=[school])
    assert ask(client, "category") == {"questions": [], "remaining": 0}  # 같은 카테고리의 단어가 없다
    add_word(session, "校長", "こうちょう", ("교장",), categories=[school])
    add_word(session, "工場", "こうじょう", ("공장",))
    assert ask(client, "category")["questions"] == []  # 오답이 둘뿐이다
    add_word(session, "旅行", "りょこう", ("여행",))
    question, = ask(client, "category", exclude=[one.id + 1])["questions"]
    assert sorted(options_of(question)[1]) == sorted(["給食", "工場", "旅行"])
    assert client.get("/api/quiz/types").json()["askable"]["category"] == 2


def test_relation_options(session, client):
    food = add_category(session, "식사")
    target = add_word(session, "説明", "せつめい", ("설명",), pos="명사, する동사, 타동사")
    same = add_word(session, "解説", "かいせつ", ("해설",), pos="명사, する동사, 타동사")
    near = add_word(session, "釈明", "しゃくめい", ("석명",), pos="명사, する동사, 타동사")
    opposite = add_word(session, "誤解", "ごかい", ("오해",), pos="명사, する동사, 타동사")
    relate(session, target, same, "동의")
    relate(session, target, near, "유의")
    relate(session, target, opposite, "반의")
    # 정답과 관계가 있는 단어, 그 단어와 관계가 있는 단어, 뜻이 겹치는 단어는 오답이 아니다.
    twice = add_word(session, "弁解", "べんかい", ("변해",), pos="명사, する동사")
    relate(session, same, twice, "유의")
    further = add_word(session, "弁明", "べんめい", ("변명",), pos="명사, する동사")
    relate(session, twice, further, "유의")
    add_word(session, "解明", "かいめい", ("설명", "해명"), pos="명사, する동사")
    add_word(session, "説明", "ときあかし", ("풀이",), pos="명사")
    # 품사가 같고 한자를 함께 쓰는 단어를 먼저 쓴다.
    kin = [add_word(session, surface, "よみ", (surface,), pos="명사, する동사") for surface in ("説得", "証明", "解決", "誤算")]
    add_word(session, "小説", "しょうせつ", ("소설",), pos="명사")
    add_word(session, "給食", "きゅうしょく", ("급식",), pos="명사, する동사", categories=[food])
    hidden = add_word(session, "説教", "せっきょう", ("설교",), pos="명사, する동사", agent_done=False)
    relate(session, target, hidden, "유의")

    others = [word.id for word in session.scalars(select(Word)) if word.id != target.id]
    answers = set()
    for question in repeat(client, "synonym", times=30, exclude=others):
        answer, wrong = options_of(question)
        answers.add(answer)
        assert question["answer_word"]["surface"] == answer and "note" not in question
        assert not set(wrong) & {"解説", "釈明", "誤解", "弁解", "解明", "説明", "説教", "小説", "給食"}
        # 弁明은 解説에서 두 번 건너 닿는다. 정답이 解説일 때만 뺀다.
        assert set(wrong) <= {"説得", "証明", "解決", "誤算", "弁明"} - ({"弁明"} if answer == "解説" else set())
    assert answers == {"解説", "釈明"}  # 처리 중인 단어는 정답이 아니다
    for question in repeat(client, "antonym", times=10, exclude=others):
        answer, wrong = options_of(question)
        # 반의어에서는 문제의 단어와 뜻이 겹치는 解明도 오답이 된다. 반대말이 아니기 때문이다.
        assert answer == "誤解" and set(wrong) <= {word.surface for word in kin} | {"弁明", "解明"}
    counts = client.get("/api/quiz/types").json()["askable"]
    # 관계의 양쪽에서 낸다. 弁解와 弁明도 서로의 문제가 된다.
    assert (counts["synonym"], counts["antonym"]) == (5, 2)


def test_relation_falls_back_and_skips_when_short(session, client):
    one = add_word(session, "増加", "ぞうか", ("증가",), pos="명사, する동사")
    other = add_word(session, "減少", "げんしょう", ("감소",), pos="명사, する동사")
    relate(session, one, other, "반의")
    add_word(session, "大きい", "おおきい", ("크다",), pos="い형용사", kinds="훈독")
    add_word(session, "山", "やま", ("산",), pos="명사", kinds="훈독")
    assert ask(client, "antonym") == {"questions": [], "remaining": 0}
    assert ask(client, "synonym") == {"questions": [], "remaining": 0}
    add_word(session, "ゆっくり", "ゆっくり", ("천천히",), pos="부사", kinds="훈독")
    batch = ask(client, "antonym")
    assert {question["surface"] for question in batch["questions"]} == {"増加", "減少"} and batch["remaining"] == 0
    for question in batch["questions"]:
        assert sorted(options_of(question)[1]) == sorted(["大きい", "山", "ゆっくり"])
    assert ask(client, "synonym")["questions"] == []


def test_types_of_an_empty_wordbook_and_invalid_type(client):
    assert client.get("/api/quiz/types").json() == {"askable": {
        "reading": 0, "meaning": 0, "surface": 0, "category": 0, "synonym": 0, "antonym": 0,
        "kanji": 0, "blank": 0, "underline": 0, "listening": 0, "arrange": 0, "pattern": 0,
    }}
    for kind in (*WORD_TYPES, "kanji", "blank", "underline", "listening", "arrange", "pattern", "retry"):
        assert ask(client, kind) == {"questions": [], "remaining": 0}
    response = client.post("/api/quiz", json={"type": "speaking"})
    assert (response.status_code, response.json()["code"]) == (400, "invalid")


def miss(client, word, kind, picked):
    return client.post("/api/quiz/answers", json={"word_id": word.id, "type": kind, "picked": picked, "right": False})


def test_misses_are_kept_listed_and_deleted(session, client):
    first = add_word(session, "工場", "こうじょう", ("공장",))
    second = add_word(session, "勘案", "かんあん", ("감안", "고려"))
    third = add_word(session, "説明", "せつめい", ("설명",), needs_review=True)
    assert client.get("/api/quiz/misses").json() == {"items": []}

    assert miss(client, first, "reading", "こうしょう").status_code == 204
    assert miss(client, second, "meaning", "공장").status_code == 204
    assert miss(client, third, "synonym", "証明").status_code == 204
    assert miss(client, first, "surface", " 交渉 ").status_code == 204
    items = client.get("/api/quiz/misses").json()["items"]
    # 단어마다 한 줄이고 마지막에 틀린 것이 위다. 횟수는 유형을 가리지 않고 센다.
    assert [(item["word"]["surface"], item["count"], item["type"], item["picked"]) for item in items] == [
        ("工場", 2, "surface", "交渉"), ("説明", 1, "synonym", "証明"), ("勘案", 1, "meaning", "공장"),
    ]
    assert items[0]["word"] == {
        "surface": "工場", "readings": [{"id": first.id, "reading": "こうじょう"}], "glosses": ["공장"],
        "kanji": [{"char": "工", "status": "등록"}, {"char": "場", "status": "등록"}],
        "needs_review": False, "processing": False,
    }
    assert items[1]["word"]["needs_review"] is True
    assert items[0]["at"].startswith("20") and items[0]["at"] >= items[2]["at"]

    # 줄을 지우면 그 단어의 것이 모두 지워지고 다시 나오지 않는다. 다시 틀리면 한 번부터 센다.
    assert client.delete(f"/api/quiz/misses/{first.id}").status_code == 204
    assert [item["word"]["surface"] for item in client.get("/api/quiz/misses").json()["items"]] == ["説明", "勘案"]
    assert session.scalar(select(func.count()).select_from(QuizMiss)) == 2
    assert client.delete(f"/api/quiz/misses/{first.id}").status_code == 204
    assert miss(client, first, "reading", "こじょう").status_code == 204
    top = client.get("/api/quiz/misses").json()["items"][0]
    assert (top["word"]["surface"], top["count"], top["picked"]) == ("工場", 1, "こじょう")

    # 단어를 지우면 이력도 함께 지워진다.
    session.delete(session.get(Word, second.id))
    session.commit()
    assert [item["word"]["surface"] for item in client.get("/api/quiz/misses").json()["items"]] == ["工場", "説明"]


@pytest.mark.parametrize("body", [
    None, [], {}, {"word_id": "1", "type": "reading", "picked": "こ", "right": False},
    {"word_id": True, "type": "reading", "picked": "こ", "right": False},
    {"word_id": 1, "type": "retry", "picked": "こ", "right": False}, {"word_id": 1, "type": "reading", "right": False},
    {"word_id": 1, "type": "reading", "picked": "", "right": False},
    {"word_id": 1, "type": "reading", "picked": "  ", "right": False},
    {"word_id": 1, "type": "reading", "picked": 3, "right": False}, {"word_id": 1, "type": "reading", "picked": "こ"},
    {"word_id": 1, "type": "reading", "picked": "こ", "right": 0},
])
def test_invalid_misses(session, client, body):
    add_word(session, "工場", "こうじょう", ("공장",))
    response = client.post("/api/quiz/answers", json=body)
    assert (response.status_code, response.json()["code"]) == (400, "invalid")
    assert client.get("/api/quiz/misses").json() == {"items": []}
    assert client.get("/api/quiz/tally").json()["types"]["reading"] == {"asked": 0, "right": 0}


def test_miss_of_a_missing_word(client):
    for word_id in (999, 10**30):
        response = client.post("/api/quiz/answers", json={"word_id": word_id, "type": "reading", "picked": "こ", "right": True})
        assert (response.status_code, response.json()) == (404, {"code": "not_found", "message": "그런 단어가 없다"})
    assert client.delete("/api/quiz/misses/999").status_code == 204
    assert client.delete("/api/quiz/misses/abc").status_code == 400


def test_merging_words_keeps_the_misses(session, client):
    from yomori.notefix import merge_words

    source = add_word(session, "工場", "こうば", ("공장",))
    target = add_word(session, "工場", "こうじょう", ("공장",))
    assert miss(client, source, "meaning", "여행").status_code == 204
    merge_words(session, session.get(Word, source.id), session.get(Word, target.id))
    session.commit()
    item, = client.get("/api/quiz/misses").json()["items"]
    assert item["word"]["readings"] == [{"id": target.id, "reading": "こうじょう"}] and item["picked"] == "여행"


def write_dictionary(tmp_path, rows):
    """사전 파일을 만든다. rows는 (표제어, 표기, 읽기, [영어 뜻])이다."""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from yomori.jmdict.models import DictSense

    dictionary = create_engine(f"sqlite:///{tmp_path / 'data' / 'jmdict.sqlite3'}")
    DictionaryBase.metadata.create_all(dictionary)
    with Session(dictionary) as forms:
        for entry_id, surface, reading, glosses in rows:
            forms.add(DictForm(surface=surface, reading=reading, common=True, entry_id=entry_id, is_kanji=True))
            forms.add(DictSense(entry_id=entry_id, pos=["n"], glosses=glosses, applies_to_kanji=["*"], applies_to_kana=["*"]))
        forms.commit()
    dictionary.dispose()


def test_category_never_offers_a_word_meaning_the_same_as_the_answer(session, client):
    school, job = add_category(session, "학교"), add_category(session, "직업")
    target = add_word(session, "学生", "がくせい", ("학생",), categories=[school])
    add_word(session, "教師", "きょうし", ("교사",), categories=[school])
    add_word(session, "先生", "せんせい", ("선생", "교사"), categories=[job])
    for surface in ("医者", "画家", "大工", "工場"):
        add_word(session, surface, "よみ", (surface,), categories=[job])
    others = [word.id for word in session.scalars(select(Word)) if word.id != target.id]
    for question in repeat(client, "category", times=30, exclude=others):
        assert "先生" not in options_of(question)[1]


def test_word_types_judge_a_wrong_option_by_every_word_spelled_that_way(session, client):
    """보기에는 표기만 보인다. 生(なま)가 오답이어도 生(せい)가 정답이면 쓰지 않는다. 확인 필요인 단어도 센다."""
    school, food = add_category(session, "학교"), add_category(session, "식사")
    target = add_word(session, "学生", "がくせい", ("학생",), categories=[school])
    add_word(session, "教師", "きょうし", ("교사",), categories=[school])
    add_word(session, "生", "なま", ("날것",), categories=[food], kinds="훈독")
    add_word(session, "生", "せい", ("삶",), categories=[school], needs_review=True)
    for surface in ("医者", "画家", "大工", "工場"):
        add_word(session, surface, "よみ", (surface,), categories=[food])
    others = [word.id for word in session.scalars(select(Word)) if word.id != target.id]
    for question in repeat(client, "category", times=30, exclude=others):
        assert "生" not in question["options"]

    # 관계도 같다. 関心(かんしん, 관심)과 이어진 것은 感心(かんしん)이 아니라 다른 읽기의 단어다.
    one = add_word(session, "興味", "きょうみ", ("흥미",), pos="명사")
    two = add_word(session, "関心", "かんしん", ("관심",), pos="명사")
    relate(session, one, two, "유의")
    hidden = add_word(session, "興趣", "きょうしゅ", ("흥취",), pos="명사", needs_review=True)
    relate(session, one, hidden, "유의")
    add_word(session, "興趣", "こうしゅ", ("다른 흥취",), pos="명사")
    for surface in ("興奮", "趣味", "関係", "味方"):
        add_word(session, surface, "よみ", (surface,), pos="명사")
    others = [word.id for word in session.scalars(select(Word)) if word.id != one.id]
    for question in repeat(client, "synonym", times=30, exclude=others):
        assert "興趣" not in question["options"]


def test_relation_follows_two_hops_through_hidden_words(session, client):
    target = add_word(session, "説明", "せつめい", ("설명",), pos="명사")
    answer = add_word(session, "解説", "かいせつ", ("해설",), pos="명사")
    relate(session, target, answer, "동의")
    hidden = add_word(session, "叙述", "じょじゅつ", ("서술",), pos="명사", needs_review=True)
    relate(session, target, hidden, "유의")
    # 解明은 한자를 함께 써서 먼저 고를 단어다. 숨은 叙述을 거쳐 説明에 닿으므로 쓰지 않는다.
    far = add_word(session, "解明", "かいめい", ("해명",), pos="명사")
    relate(session, hidden, far, "유의")
    for surface in ("説得", "解決", "証明", "誤算"):
        add_word(session, surface, "よみ", (surface,), pos="명사")
    others = [word.id for word in session.scalars(select(Word)) if word.id != target.id]
    seen = set()
    for question in repeat(client, "synonym", times=30, exclude=others):
        seen.update(options_of(question)[1])
    assert seen == {"説得", "解決", "証明"}


def test_dictionary_meanings_keep_near_synonyms_out(session, client, tmp_path):
    """한국어 뜻은 한자어로 옮긴 것이 많아 겹치지 않는다(빈곤, 궁핍). 사전의 영어 뜻이 겹치면 오답으로 쓰지 않는다."""
    poor = add_word(session, "貧乏", "びんぼう", ("가난",), pos="명사")
    poverty = add_word(session, "貧困", "ひんこん", ("빈곤",), pos="명사")
    relate(session, poor, poverty, "유의")
    rich = add_word(session, "裕福", "ゆうふく", ("유복",), pos="명사")
    relate(session, poor, rich, "반의")
    add_word(session, "窮乏", "きゅうぼう", ("궁핍",), pos="명사")  # poverty: 貧困과 겹친다
    add_word(session, "貧窮", "ひんきゅう", ("빈궁",), pos="명사")  # great poverty: 뒤 낱말이 겹친다
    add_word(session, "富裕", "ふゆう", ("부유",), pos="명사")  # wealthy: 반의어의 정답 裕福과 겹친다
    for surface in ("貧弱", "困難", "乏しい", "裕度", "福祉"):
        add_word(session, surface, "よみ", (surface,), pos="명사")
    write_dictionary(tmp_path, [
        ("1", "貧乏", "びんぼう", ["poverty-stricken", "poor"]), ("2", "貧困", "ひんこん", ["poverty", "penury"]),
        ("3", "窮乏", "きゅうぼう", ["poverty", "privation"]), ("4", "貧窮", "ひんきゅう", ["great poverty"]),
        ("5", "裕福", "ゆうふく", ["wealthy", "rich"]), ("6", "富裕", "ふゆう", ["wealthy", "affluent"]),
        ("7", "貧弱", "よみ", ["meagre"]), ("8", "困難", "よみ", ["difficulty"]),
    ])
    others = [word.id for word in session.scalars(select(Word)) if word.id != poor.id]
    for question in repeat(client, "synonym", times=30, exclude=others):
        assert not {"窮乏", "貧窮"} & set(options_of(question)[1])
    seen = set()
    for question in repeat(client, "antonym", times=30, exclude=others):
        wrong = options_of(question)[1]
        assert "富裕" not in wrong
        seen.update(wrong)
    # 반의어에서는 문제의 단어와 뜻이 비슷한 단어가 좋은 오답이다. 정답과 뜻이 같지만 않으면 쓴다.
    assert {"窮乏", "貧窮"} <= seen

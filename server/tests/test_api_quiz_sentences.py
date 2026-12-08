"""비슷한 한자, 빈칸, 밑줄, 읽기 맞히기의 새 오답, 퀴즈의 기록과 다시 풀기."""
import random
from random import Random

import pytest
from alembic import command
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.orm import Session

from test_admin import BACKEND_OPTIONS
from test_api_quiz import add_word, ask, ask_all
from test_api_quiz_more import options_of, relate
from yomori.api import quiz as quiz_api
from yomori.api.quiz_conjugate import conjugate, conjugation_class, keys_of
from yomori.api.quiz_readings import segments, swaps, wrong_readings
from yomori.jmdict.models import DictForm, DictionaryBase, DictKanji, DictSense
from yomori.kanjirel.models import DictKanjiSimilar
from yomori.main import create_app
from yomori.models import Example, Kanji, KanjiReading, QuizMiss, QuizTally, Word


@pytest.fixture
def client(database, monkeypatch):
    monkeypatch.setattr(quiz_api, "rng", random.Random(22))
    with TestClient(create_app(), backend_options=BACKEND_OPTIONS) as client:
        yield client


def write_dictionary(tmp_path, words=(), kanji=(), similar=()):
    """사전 파일. words는 (표기, 읽기, 품사 꼬리표, 영어 뜻), kanji는 (한자, 음, 훈), similar는 (한자, 닮은 한자)다."""
    engine = create_engine(f"sqlite:///{tmp_path / 'data' / 'jmdict.sqlite3'}")
    DictionaryBase.metadata.create_all(engine)
    with Session(engine) as dictionary:
        for number, (surface, reading, pos, glosses) in enumerate(words):
            dictionary.add(DictForm(surface=surface, reading=reading, common=True, entry_id=str(number), is_kanji=True))
            dictionary.add(DictSense(
                entry_id=str(number), pos=list(pos), glosses=list(glosses), applies_to_kanji=["*"], applies_to_kana=["*"],
            ))
        for char, on, kun in kanji:
            dictionary.add(DictKanji(char=char, on=list(on), kun=list(kun), korean=[]))
        for char, other in similar:
            dictionary.add(DictKanjiSimilar(char=char, other=other, source="lookalike", score=None))
        dictionary.commit()
    engine.dispose()


def example(session, word, sentence, form, korean="뜻", unsure=False):
    session.add(Example(
        word_id=word.id, sentence=sentence, reading="よみ", korean=korean, form=form, written_by="에이전트", unsure=unsure,
    ))
    session.commit()


def repeat(client, kind, times=15, **body):
    return [question for _ in range(times) for question in ask(client, kind, **body)["questions"]]


# 활용


def test_conjugation_class():
    assert conjugation_class(["v5b", "vi"]) == "v5b" and conjugation_class(["v1", "vt"]) == "v1"
    assert conjugation_class(["adj-i"]) == "adj-i"
    # 종류가 둘이거나 불규칙한 것은 다루지 않는다.
    for tags in (["v5r", "v1"], ["v5r-i"], ["adj-ix"], ["vk"], ["vs-i"], ["n", "vs"], []):
        assert conjugation_class(tags) is None


def test_conjugate_into_the_same_form():
    past = keys_of("及ぶ", "v5b", "及んだ")
    assert past == [("ta", "")]
    assert [conjugate(*word, past) for word in (("湿る", "v5r"), ("痩せる", "v1"), ("話す", "v5s"), ("泳ぐ", "v5g"), ("死ぬ", "v5n"))] == [
        "湿った", "痩せた", "話した", "泳いだ", "死んだ",
    ]
    going = keys_of("欠ける", "v1", "欠けている")
    assert conjugate("回る", "v5r", going) == "回っている" and conjugate("行く", "v5k-s", going) == "行っている"
    assert conjugate("書く", "v5k", going) == "書いている"
    negative = keys_of("欠かす", "v5s", "欠かさない")
    assert [conjugate(*word, negative) for word in (("増やす", "v5s"), ("見る", "v1"), ("買う", "v5u"))] == [
        "増やさない", "見ない", "買わない",
    ]
    assert conjugate("飲む", "v5m", keys_of("食べる", "v1", "食べました")) == "飲みました"
    assert conjugate("軽い", "adj-i", keys_of("大きい", "adj-i", "大きかった")) == "軽かった"
    assert conjugate("軽い", "adj-i", keys_of("大きい", "adj-i", "大きくない")) == "軽くない"


def test_conjugate_refuses_what_it_cannot_be_sure_of():
    # 一段의 받는 꼴과 할 수 있는 꼴은 같다. 五段에서는 다르므로 만들지 않는다.
    either = keys_of("食べる", "v1", "食べられる")
    assert len(either) == 2
    assert conjugate("書く", "v5k", either) is None and conjugate("見る", "v1", either) == "見られる"
    # 목록에 없는 꼴
    assert keys_of("及ぶ", "v5b", "及ばせられる") == [] and keys_of("及ぶ", "v5b", "及んだろう") == []
    # 끝 글자가 종류와 맞지 않는다.
    assert keys_of("及ぶ", "v5r", "及んだ") == [] and conjugate("見る", "v5k", [("ta", "")]) is None


# 빈칸


def test_blank_noun(session, client):
    answer = add_word(session, "工場", "こうじょう", ("공장",), pos="명사")
    example(session, answer, "父は工場で自動車を作っている。", "工場", "아버지는 공장에서 자동차를 만들고 있다.")
    # 읽기가 같거나 비슷한 단어를 먼저 쓴다.
    for surface, reading in (("向上", "こうじょう"), ("交渉", "こうしょう"), ("故障", "こしょう"), ("口上", "こうじょ")):
        add_word(session, surface, reading, (surface,), pos="명사")
    for surface in ("存亡", "旅行", "結果"):
        add_word(session, surface, "よみ", (surface,), pos="명사")
    add_word(session, "工学", "こうがく", ("공학",), pos="명사")  # 한자를 함께 쓴다
    add_word(session, "立場", "たちば", ("입장",), pos="명사")  # 한자를 함께 쓴다
    add_word(session, "製作所", "せいさくしょ", ("공장",), pos="명사")  # 뜻이 같다
    add_word(session, "加工", "かこう", ("가공",), pos="명사, する동사, 타동사")  # 품사가 다르다
    add_word(session, "大きい", "おおきい", ("크다",), pos="い형용사")
    add_word(session, "自動", "じどう", ("자동차",), pos="명사")  # 뜻이 한국어 뜻에 들어 있다
    add_word(session, "考証", "こうしょう", ("고증",), pos="명사", needs_review=True)

    questions = repeat(client, "blank")
    assert questions and {question["word_id"] for question in questions} == {answer.id}
    seen = set()
    for question in questions:
        right, wrong = options_of(question)
        assert right == "工場" and len(set(question["options"])) == 4
        seen |= set(wrong)
        assert question["sentence"] == {
            "before": "父は", "form": "工場", "after": "で自動車を作っている。", "reading": "よみ",
            "korean": "아버지는 공장에서 자동차를 만들고 있다.",
        }
    assert seen == {"向上", "交渉", "故障", "口上"}
    # 읽기가 비슷한 단어가 모자라면 품사가 같은 아무 단어를 쓴다.
    session.execute(text("UPDATE word SET needs_review = 1 WHERE surface IN ('交渉', '故障', '口上')"))
    session.commit()
    seen = {option for question in repeat(client, "blank") for option in options_of(question)[1]}
    assert "向上" in seen and seen <= {"向上", "存亡", "旅行", "結果"}


def test_blank_follows_the_words_after_it(session, client):
    linked = add_word(session, "介在", "かいざい", ("개재",), pos="명사, する동사, 자동사")
    example(session, linked, "両国の間に第三者が介在した。", "介在")
    for surface in ("所在", "存在", "滞在", "駐在"):
        add_word(session, surface, "よみ", (surface,), pos="명사, する동사, 자동사")
    add_word(session, "加工", "かこう", ("가공",), pos="명사, する동사, 타동사")
    add_word(session, "平和", "へいわ", ("평화",), pos="명사")
    fine = add_word(session, "非凡", "ひぼん", ("비범",), pos="な형용사, 명사")
    example(session, fine, "彼女は非凡な才能を持っている。", "非凡")
    for surface in ("豪華", "簡素", "確実"):
        add_word(session, surface, "よみ", (surface,), pos="な형용사, 명사")
    add_word(session, "存亡", "そんぼう", ("존망",), pos="명사")

    for question in repeat(client, "blank"):
        right, wrong = options_of(question)
        if right == "介在":
            # する가 이어지므로 する동사이고 자동사인 것만
            assert set(wrong) <= {"所在", "存在", "滞在", "駐在"}
        else:
            # な가 이어지므로 な형용사만
            assert right == "非凡" and set(wrong) == {"豪華", "簡素", "確実"}


def test_blank_verb_takes_the_same_form(session, client, tmp_path):
    verbs = [
        ("及ぶ", "およぶ", ["v5b", "vi"]), ("勝つ", "かつ", ["v5t", "vi"]), ("痩せる", "やせる", ["v1", "vi"]),
        ("鎮まる", "しずまる", ["v5r", "vi"]), ("加える", "くわえる", ["v1", "vt"]), ("来る", "くる", ["vk", "vi"]),
        ("及ぼす", "およぼす", ["v5s", "vt"]), ("ある", "ある", ["v5r-i", "vi"]),
    ]
    verbs.append(("迫る", "せまる", ["v5r"]))  # 자동사인지 타동사인지 모른다
    write_dictionary(tmp_path, [(surface, reading, tags, [surface]) for surface, reading, tags in verbs])
    words = {surface: add_word(session, surface, reading, (surface,), pos="동사, 자동사") for surface, reading, _ in verbs}
    example(session, words["及ぶ"], "被害は広い地域に及んだ。", "及んだ")
    # 사전에 없는 동사는 활용의 종류를 모른다.
    add_word(session, "群がる", "むらがる", ("떼 지어 모이다",), pos="동사, 자동사")
    # 정답이 자동사인지 타동사인지 모르면 내지 않는다.
    example(session, words["迫る"], "期限が迫った。", "迫った")

    questions = [question for question in repeat(client, "blank") if question["word_id"] == words["及ぶ"].id]
    assert questions
    for question in questions:
        right, wrong = options_of(question)
        assert right == "及んだ" and set(wrong) == {"勝った", "痩せた", "鎮まった"}


def test_blank_skips_what_it_cannot_place(session, client):
    add_word(session, "存亡", "そんぼう", ("존망",), pos="명사")
    for surface in ("工学", "工芸", "人工", "立場"):
        add_word(session, surface, "よみ", (surface,), pos="명사")
    cases = [
        ("工場", "명사", "大工場で働く。", "工場", False),  # 앞에 한자가 붙었다
        ("茶", "명사", "お茶を飲む。", "茶", False),  # 높임이 붙었을 수 있다
        ("工業", "명사", "工業国になった。", "工業", False),  # 뒤에 한자가 붙었다
        ("綺麗", "명사", "部屋がきれいだ。", "きれい", False),  # 문장의 꼴이 표기와 다르다
        ("工夫", "명사", "工夫を重ねた。", "工夫", True),  # 확신하지 못한 예문
        ("勉強", "명사, する동사", "毎日勉強する。", "勉強", False),  # する가 이어지는데 자동사인지 타동사인지 모른다
        ("工面", "명사", "旅費を用意した。", "工面", False),  # 문장에 없다
        ("一層", "부사", "一層寒くなった。", "一層", False),  # 다루지 않는 품사
        ("及ぶ", "동사, 자동사", "被害が及んだ。", "及んだ", False),  # 사전이 없어 활용의 종류를 모른다
    ]
    for surface, pos, sentence, form, unsure in cases:
        word = add_word(session, surface, "よみ", (surface,), pos=pos)
        example(session, word, sentence, form, unsure=unsure)
    assert ask(client, "blank") == {"questions": [], "remaining": 0}
    assert client.get("/api/quiz/types").json()["askable"]["blank"] == 0


# 밑줄


def test_underline(session, client):
    flaw = add_word(session, "欠点", "けってん", ("결점",), pos="명사")
    short = add_word(session, "短所", "たんしょ", ("단점",), pos="명사")
    relate(session, flaw, short, "유의")
    example(session, flaw, "誰にでも欠点はある。", "欠点", "누구에게나 결점은 있다.")
    for surface in ("近所", "長所", "場所", "住所", "欠員"):  # 한자를 함께 쓰는 단어는 오답으로 쓰지 않는다
        add_word(session, surface, "よみ", (surface,), pos="명사")
    questions = repeat(client, "underline", times=5)
    assert questions == []
    for surface in ("旅行", "結果", "存亡"):
        add_word(session, surface, "よみ", (surface,), pos="명사")
    questions = repeat(client, "underline", times=5)
    # 예문이 없는 短所는 내지 않는다.
    assert questions and {question["word_id"] for question in questions} == {flaw.id}
    for question in questions:
        right, wrong = options_of(question)
        assert right == "短所" and question["answer_word"]["surface"] == "短所" and set(wrong) == {"旅行", "結果", "存亡"}
        assert question["sentence"]["form"] == "欠点" and question["sentence"]["before"] == "誰にでも"
    session.execute(text("UPDATE example SET unsure = 1"))
    session.commit()
    assert ask(client, "underline")["questions"] == []


# 비슷한 한자


def test_kanji(session, client, tmp_path):
    future = add_word(session, "未来", "みらい", ("미래",))
    add_word(session, "本来", "ほんらい", ("본래",))
    for char in "末夫天":
        session.add(Kanji(char=char, status="임시"))
    session.commit()
    write_dictionary(tmp_path, similar=[("未", "末"), ("未", "本"), ("未", "夫"), ("未", "天"), ("来", "米"), ("本", "木")])
    questions = repeat(client, "kanji", times=10)
    assert questions and {question["word_id"] for question in questions} == {future.id}
    seen = set()
    for question in questions:
        right, wrong = options_of(question)
        assert question["masked"] == "□来" and right == "未" and question["glosses"] == ["미래"]
        seen |= set(wrong)
    # 米는 단어장의 한자가 아니다. 本来(ほんらい)는 읽기가 달라 오답으로 써도 된다.
    assert seen == {"末", "本", "夫", "天"}
    assert client.get("/api/quiz/types").json()["askable"]["kanji"] == 1


def test_kanji_never_offers_another_spelling_of_the_answer(session, client, tmp_path):
    add_word(session, "未来", "みらい", ("미래",))
    for char in "末本夫":
        session.add(Kanji(char=char, status="임시"))
    session.commit()
    # 사전에 末来(みらい)가 있으면 末도 맞는 답이다. 남는 것이 둘이라 내지 못한다.
    write_dictionary(tmp_path, [("末来", "みらい", ["n"], ["future"])], similar=[("未", "末"), ("未", "本"), ("未", "夫")])
    assert ask(client, "kanji")["questions"] == []


def test_kanji_never_offers_a_spelling_the_wordbook_reads_that_way(session, client, tmp_path):
    add_word(session, "未来", "みらい", ("미래",))
    add_word(session, "末来", "みらい", ("미래",), agent_done=False)
    for char in "本夫":
        session.add(Kanji(char=char, status="임시"))
    session.commit()
    write_dictionary(tmp_path, similar=[("未", "末"), ("未", "本"), ("未", "夫")])
    assert ask(client, "kanji")["questions"] == []


def test_kanji_needs_the_dictionary(session, client):
    add_word(session, "未来", "みらい", ("미래",))
    assert ask(client, "kanji") == {"questions": [], "remaining": 0}


# 읽기 맞히기의 새 오답


READINGS = {
    "会": [("음", "カイ", ""), ("음", "エ", ""), ("훈", "あう", "会う")],
    "話": [("음", "ワ", ""), ("훈", "はなし", "話"), ("훈", "はなす", "話す")],
    "逃": [("음", "トウ", ""), ("훈", "にげる", "逃げる")],
}


def test_segments_and_swaps():
    assert [(segment.char, segment.start, segment.end, segment.kind) for segment in segments("会話", "かいわ", READINGS)] == [
        ("会", 0, 2, "음독"), ("話", 2, 3, "음독"),
    ]
    # 가를 수 없거나(大人) 사전에 없는 한자
    assert segments("大人", "おとな", READINGS) is None
    assert sorted((edit.kind, edit.text) for edit in swaps("会話", "かいわ", READINGS, READINGS)) == [
        ("다른 음", "え"), ("음훈", "はなし"),
    ]
    # 뒤에 가나가 붙은 한자는 바꾸지 않는다(とうげる).
    assert segments("逃げる", "にげる", READINGS) is not None
    assert swaps("逃げる", "にげる", READINGS, READINGS) == []
    # 바꿔 넣는 읽기는 choices에서 온다.
    assert [edit.text for edit in swaps("会話", "かいわ", READINGS, {"話": READINGS["話"]})] == ["はなし"]


def test_swaps_never_leave_a_small_tsu_before_a_sound_it_cannot_take():
    readings = {"立": [("음", "リツ", ""), ("음", "リュウ", "")], "夏": [("음", "カ", ""), ("음", "ゲ", ""), ("훈", "なつ", "夏")]}
    extra = swaps("立夏", "りっか", readings, readings)
    assert any(edit.text == "なつ" for edit in extra)
    for seed in range(30):
        wrong = wrong_readings("立夏", "りっか", True, set(), Random(seed), extra) or []
        assert not any("っな" in option or option.endswith("っ") for option in wrong), wrong


def test_swaps_only_when_the_old_changes_are_short():
    extra = swaps("会話", "かいわ", READINGS, READINGS)
    for seed in range(20):
        wrong = wrong_readings("会話", "かいわ", True, set(), Random(seed), extra)
        assert wrong and len(set(wrong)) == 3 and "かいわ" not in wrong
        assert set(wrong) <= {"えわ", "かいはなし", "えはなし", "がいわ", "がいはなし"}
    # 탁음, 장음, 촉음으로 만들 수 있으면 예전과 같다.
    for seed in range(20):
        assert wrong_readings("工場", "こうじょう", True, set(), Random(seed), extra) == wrong_readings(
            "工場", "こうじょう", True, set(), Random(seed),
        )


def test_reading_asks_more_words_with_the_kanji_dictionary(session, client, tmp_path):
    talk = add_word(session, "会話", "かいわ")
    assert ask(client) == {"questions": [], "remaining": 0}
    speech = session.scalar(select(Kanji).where(Kanji.char == "話"))
    session.add_all([KanjiReading(kanji=speech, kind="음", reading="わ"), KanjiReading(kanji=speech, kind="훈", reading="はなし", surface="話")])
    session.commit()
    write_dictionary(tmp_path, [("会話", "えわ", ["n"], ["x"])], kanji=[
        ("会", ["カイ", "エ"], ["あ.う"]), ("話", ["ワ"], ["はな.す", "はなし"]),
    ])
    questions = repeat(client, "reading", times=10)
    assert {question["word_id"] for question in questions} == {talk.id}
    for question in questions:
        right, wrong = options_of(question)
        # えわ는 사전에 실린 읽기라 쓰지 않는다. 그래서 会를 え로 바꾼 것은 모두 빠진다.
        assert right == "かいわ" and set(wrong) == {"かいはなし", "がいわ", "がいはなし"}


def test_reading_swaps_take_the_book_card_first(session, client, tmp_path):
    add_word(session, "会話", "かいわ")
    meeting = session.scalar(select(Kanji).where(Kanji.char == "会"))
    session.add(KanjiReading(kanji=meeting, kind="음", reading="かい"))
    session.commit()
    write_dictionary(tmp_path, kanji=[("会", ["カイ", "エ"], []), ("話", ["ワ"], ["はなし"])])
    # 카드에 없는 え는 쓰지 않는다. 카드가 없는 話는 사전의 음만 쓰므로 はなし도 쓰지 않는다. 바꿀 것이 없어 내지 못한다.
    assert ask(client) == {"questions": [], "remaining": 0}


# 기록과 다시 풀기


def answer(client, word, kind, right, picked="고른 것"):
    return client.post("/api/quiz/answers", json={"word_id": word.id, "type": kind, "picked": picked, "right": right})


def test_answers_are_counted_and_right_answers_take_misses_down(session, client):
    factory = add_word(session, "工場", "こうじょう", ("공장",))
    plan = add_word(session, "勘案", "かんあん", ("감안",))
    assert client.get("/api/quiz/tally").json()["types"]["reading"] == {"asked": 0, "right": 0}
    assert answer(client, factory, "reading", False, "こうしょう").status_code == 204
    assert answer(client, factory, "reading", True).status_code == 204
    assert answer(client, factory, "meaning", False, "감안").status_code == 204
    assert answer(client, plan, "reading", True).status_code == 204
    assert answer(client, plan, "blank", False, "工場").status_code == 204
    types = client.get("/api/quiz/tally").json()["types"]
    assert types["reading"] == {"asked": 3, "right": 2} and types["meaning"] == {"asked": 1, "right": 0}
    assert types["blank"] == {"asked": 1, "right": 0} and types["kanji"] == {"asked": 0, "right": 0}
    assert set(types) == {
        "reading", "meaning", "surface", "category", "synonym", "antonym", "kanji", "blank", "underline",
        "listening", "arrange", "pattern",
    }

    # 읽기를 다시 맞혀도 뜻에서 틀린 것이 남는다. 줄은 남은 것의 마지막이다. 횟수는 다시 맞힌 것까지 센다.
    items = client.get("/api/quiz/misses").json()["items"]
    assert [(item["word"]["surface"], item["count"], item["type"], item["picked"]) for item in items] == [
        ("勘案", 1, "blank", "工場"), ("工場", 2, "meaning", "감안"),
    ]
    assert answer(client, factory, "meaning", True).status_code == 204
    assert [item["word"]["surface"] for item in client.get("/api/quiz/misses").json()["items"]] == ["勘案"]
    # 지우지는 않는다. 다시 틀리면 줄이 돌아오고 앞의 것까지 센다.
    assert session.scalar(select(func.count()).select_from(QuizMiss).where(QuizMiss.word_id == factory.id)) == 2
    assert answer(client, factory, "surface", False, "交渉").status_code == 204
    top = client.get("/api/quiz/misses").json()["items"][0]
    assert (top["word"]["surface"], top["count"], top["type"]) == ("工場", 3, "surface")
    # 줄을 지우면 기록은 남는다.
    assert client.delete(f"/api/quiz/misses/{factory.id}").status_code == 204
    assert client.get("/api/quiz/tally").json()["types"]["reading"] == {"asked": 3, "right": 2}


def test_retry_asks_the_missed_words_in_the_type_they_were_missed(session, client):
    words = [add_word(session, surface, reading, (gloss,)) for surface, reading, gloss in (
        ("工場", "こうじょう", "공장"), ("旅行", "りょこう", "여행"), ("結果", "けっか", "결과"), ("学校", "がっこう", "학교"),
        ("交番", "こうばん", "파출소"), ("地球", "ちきゅう", "지구"),
    )]
    hidden = add_word(session, "受験", "じゅけん", ("수험",), needs_review=True)
    assert ask(client, "retry") == {"questions": [], "remaining": 0}
    answer(client, words[0], "reading", False)
    answer(client, words[1], "meaning", False)
    answer(client, words[2], "reading", False)
    answer(client, words[2], "reading", True)  # 다시 맞혔다
    answer(client, hidden, "reading", False)  # 확인 필요인 단어는 내지 않는다

    batch = ask(client, "retry")
    assert batch["remaining"] == 0
    assert sorted((question["word_id"], question["type"]) for question in batch["questions"]) == [
        (words[0].id, "reading"), (words[1].id, "meaning"),
    ]
    for question in batch["questions"]:
        right, _ = options_of(question)
        assert right == (question["reading"] if question["type"] == "reading" else ", ".join(question["glosses"]))
    one = ask(client, "retry", count=1)
    assert len(one["questions"]) == 1 and one["remaining"] == 1
    rest = ask(client, "retry", exclude=[one["questions"][0]["word_id"]])
    assert len(rest["questions"]) == 1 and rest["remaining"] == 0
    # 범위는 걸지 않는다.
    assert len(ask(client, "retry", category_id=None)["questions"]) == 2


def test_merging_words_adds_up_the_tally(session, client):
    from yomori.notefix import merge_words

    source = add_word(session, "工場", "こうば", ("공장",))
    target = add_word(session, "工場", "こうじょう", ("공장",))
    answer(client, source, "meaning", True)
    answer(client, source, "reading", False)
    answer(client, target, "meaning", False)
    merge_words(session, session.get(Word, source.id), session.get(Word, target.id))
    session.commit()
    rows = {row.type: (row.asked, row.right) for row in session.scalars(select(QuizTally).where(QuizTally.word_id == target.id))}
    assert rows == {"meaning": (2, 1), "reading": (1, 0)}


def test_migration_keeps_the_misses(database):
    config, engine = database
    command.downgrade(config, "0007")
    with engine.begin() as connection:
        connection.execute(text(
            "INSERT INTO word (id, surface, reading, source, agent_done, needs_review, edited, created_at, updated_at)"
            " VALUES (1, '工場', 'こうじょう', '책', 1, 0, 0, '2026-11-29 00:00:00', '2026-11-29 00:00:00')"
        ))
        connection.execute(text(
            "INSERT INTO quiz_miss (word_id, type, picked, created_at) VALUES (1, 'reading', 'こうしょう', '2026-11-29 00:00:00')"
        ))
    command.upgrade(config, "head")
    with engine.begin() as connection:
        assert connection.execute(text("SELECT word_id, type, picked, cleared FROM quiz_miss")).all() == [
            (1, "reading", "こうしょう", 0),
        ]
        connection.execute(text(
            "INSERT INTO quiz_miss (word_id, type, picked, created_at, cleared) VALUES (1, 'kanji', '末', '2026-11-29 00:00:00', 0)"
        ))


# 예문 여럿 (29)


def test_blank_and_underline_pick_one_of_the_words_examples(session, client):
    answer = add_word(session, "工場", "こうじょう", ("공장",), pos="명사")
    for surface, reading in (("向上", "こうじょう"), ("交渉", "こうしょう"), ("故障", "こしょう"), ("口上", "こうじょ")):
        add_word(session, surface, reading, (surface,), pos="명사")
    flaw = add_word(session, "欠点", "けってん", ("결점",), pos="명사")
    short = add_word(session, "短所", "たんしょ", ("단점",), pos="명사")
    relate(session, flaw, short, "유의")
    for surface in ("旅行", "結果", "存亡"):
        add_word(session, surface, "よみ", (surface,), pos="명사")
    example(session, answer, "父は工場で自動車を作っている。", "工場", "아버지는 공장에서 자동차를 만들고 있다.")
    example(session, answer, "工場の見学に行った。", "工場", "공장 견학을 갔다.")
    # 빈칸을 만들 수 없는 예문(앞에 한자가 붙었다)과 확신하지 못한 예문은 고르지 않는다.
    example(session, answer, "大工場で働く。", "工場", "큰 공장에서 일한다.")
    example(session, answer, "工場が閉鎖された。", "工場", "공장이 폐쇄되었다.", unsure=True)
    example(session, flaw, "誰にでも欠点はある。", "欠点", "누구에게나 결점은 있다.")
    example(session, flaw, "欠点を直したい。", "欠点", "결점을 고치고 싶다.")

    blanks = {
        question["sentence"]["before"] + question["sentence"]["after"]
        for question in repeat(client, "blank", times=20) if question["word_id"] == answer.id
    }
    assert blanks == {"父はで自動車を作っている。", "の見学に行った。"}
    underlined = {question["sentence"]["after"] for question in repeat(client, "underline", times=20)}
    assert underlined == {"はある。", "を直したい。"}
    # 단어 하나는 예문이 여럿이어도 한 문제다.
    assert client.get("/api/quiz/types").json()["askable"]["underline"] == 1

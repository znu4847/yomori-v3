"""듣기, 문장 만들기, 붙는 꼴의 문제와 오답, 기록과 다시 풀기."""
import random

import pytest
from fastapi.testclient import TestClient

from test_admin import BACKEND_OPTIONS
from test_api_quiz import add_word, ask, ask_all
from test_api_quiz_more import options_of
from test_api_quiz_sentences import answer, example
from yomori.api import quiz as quiz_api
from yomori.api.quiz_pieces import pieces
from yomori.api.quiz_words import pattern_forms, pattern_key, pattern_shown, sound
from yomori.importer.expressions import EXPRESSION_SOURCE
from yomori.main import create_app


@pytest.fixture
def client(database, monkeypatch):
    monkeypatch.setattr(quiz_api, "rng", random.Random(28))
    with TestClient(create_app(), backend_options=BACKEND_OPTIONS) as client:
        yield client


def as_expression(session, word):
    """단어를 표현으로 바꾼다. 표현은 출처로 알아본다."""
    word.source = EXPRESSION_SOURCE
    session.commit()
    return word


def askable(client, kind):
    return client.get("/api/quiz/types").json()["askable"][kind]


def repeat(client, kind, times=15, **body):
    return [question for _ in range(times) for question in ask(client, kind, **body)["questions"]]


# 조각 나누기


@pytest.mark.parametrize(("sentence", "expected"), [
    ("汚れた床を雑巾で拭いた。", ["汚れた", "床を", "雑巾で", "拭いた。"]),
    # 이어지는 명사, 명사와 する, て와 いる는 한 조각이다.
    ("駅前で道路工事が始まった。", ["駅前で", "道路工事が", "始まった。"]),
    ("傷口を三角巾でしっかり固定した。", ["傷口を", "三角巾で", "しっかり", "固定した。"]),
    ("父は工場で自動車を作っている。", ["父は", "工場で", "自動車を", "作っている。"]),
    # 동사의 연용형과 그 뒤의 동사는 한 조각이다. 쉼표는 앞 조각에 붙는다.
    ("子どもの永久歯が生え始めた。", ["子どもの", "永久歯が", "生え始めた。"]),
    ("凶年が続き、村は苦しんだ。", ["凶年が", "続き、", "村は", "苦しんだ。"]),
    # 조사 뒤의 접미 명사는 앞에 붙지 않는다. 여는 괄호는 뒤 조각에 붙는다.
    ("弓を引いて的を狙った。", ["弓を", "引いて", "的を", "狙った。"]),
    ("「及ばす」は通常、「及ぼす」と書く。", ["「及ばす」は", "通常、", "「及ぼす」と", "書く。"]),
])
def test_pieces(sentence, expected):
    assert list(pieces(sentence)) == expected
    assert "".join(pieces(sentence)) == sentence


# 문장 만들기


def test_arrange_shuffles_the_pieces_of_the_example(session, client):
    rag = add_word(session, "雑巾", "ぞうきん", ("걸레",))
    example(session, rag, "汚れた床を雑巾で拭いた。", "雑巾", korean="더러워진 바닥을 걸레로 닦았다.")
    questions = repeat(client, "arrange", times=20)
    assert len(questions) == 20 and askable(client, "arrange") == 1
    orders = set()
    for question in questions:
        assert question["word_id"] == rag.id
        assert question["options"] == ["汚れた床を雑巾で拭いた。"] and question["answer"] == 0
        assert sorted(question["pieces"]) == sorted(["汚れた", "床を", "雑巾で", "拭いた。"])
        # 섞은 것은 원래 문장과 다르다.
        assert "".join(question["pieces"]) != "汚れた床を雑巾で拭いた。"
        assert question["sentence"] == {
            "before": "汚れた床を", "form": "雑巾", "after": "で拭いた。", "reading": "よみ", "korean": "더러워진 바닥을 걸레로 닦았다.",
        }
        orders.add(tuple(question["pieces"]))
    assert len(orders) > 3


def test_arrange_skips_unsure_short_long_and_hidden_examples(session, client):
    unsure = add_word(session, "乞う", "こう", ("빌다",))
    example(session, unsure, "神に豊作を乞う祭りが行われた。", "乞う", unsure=True)
    short = add_word(session, "出口", "でぐち", ("출구",))
    example(session, short, "出口はこちらです。", "出口")
    long = add_word(session, "旅行", "りょこう", ("여행",))
    example(session, long, "去年の夏に私は家族と友人と一緒に京都へ旅行に行き、古い寺を見て、写真を撮った。", "旅行")
    assert len(pieces("去年の夏に私は家族と友人と一緒に京都へ旅行に行き、古い寺を見て、写真を撮った。")) > 8
    hidden = add_word(session, "雑巾", "ぞうきん", ("걸레",), needs_review=True)
    example(session, hidden, "汚れた床を雑巾で拭いた。", "雑巾")
    assert askable(client, "arrange") == 0
    assert ask(client, "arrange") == {"questions": [], "remaining": 0}
    # 그 단어가 문장에 그 꼴로 없어도 낸다. 밑줄을 긋지 않을 뿐이다.
    plain = add_word(session, "工作", "こうさく", ("공작",))
    example(session, plain, "夏休みに木で工作をした。", "工作する")
    (question,) = ask(client, "arrange")["questions"]
    assert question["sentence"]["before"] == "夏休みに木で工作をした。" and question["sentence"]["form"] == ""


# 듣기


def test_listening_never_offers_a_spelling_that_sounds_the_same(session, client):
    words = {surface: add_word(session, surface, reading, (gloss,)) for surface, reading, gloss in (
        ("交渉", "こうしょう", "교섭"), ("高尚", "こうしょう", "고상"), ("考証", "こうしょう", "고증"),
        ("工場", "こうじょう", "공장"), ("故障", "こしょう", "고장"), ("向上", "こうじょう", "향상"),
        ("高所", "こうしょ", "고소"), ("校章", "こうしょう", "교장"), ("湖沼", "こしょう", "호소"),
    )}
    sounds = {"交渉", "高尚", "考証", "校章"}
    # 표기 맞히기는 뜻이 보이므로 같은 소리의 말을 오답으로 쓴다.
    surface = [question for question in repeat(client, "surface", times=10) if question["surface"] == "交渉"]
    assert any(set(options_of(question)[1]) & sounds for question in surface)
    listening = repeat(client, "listening", times=30)
    assert listening
    for question in listening:
        right, wrong = options_of(question)
        assert right == question["surface"] and len(set(question["options"])) == 4
        heard = words[question["surface"]].reading
        assert all(words[other].reading != heard for other in wrong), question
    assert {question["surface"] for question in listening} >= {"交渉", "工場"}


def test_sound():
    assert sound("こおり") == sound("こうり") == "こーり"
    assert sound("ほお") == sound("ほう") and sound("とお") == sound("とう")
    assert sound("せんせい") == sound("せんせえ") and sound("おにいさん") == "おにーさん"
    assert sound("ちぢむ") == sound("ちじむ") and sound("つづく") == sound("つずく")
    assert sound("こうじょう") != sound("こじょう") and sound("きょう") == "きょー"


def test_listening_never_offers_a_spelling_that_sounds_the_same_with_another_kana(session, client):
    ice = add_word(session, "氷", "こおり", ("얼음",))
    for surface, reading in (("高利", "こうり"), ("小売", "こうり"), ("凍る", "こおる"), ("故里", "こり"),
                             ("子守", "こもり"), ("小鳥", "ことり"), ("香料", "こうりょう")):
        add_word(session, surface, reading)
    questions = [question for question in repeat(client, "listening", times=20) if question["word_id"] == ice.id]
    assert questions
    for question in questions:
        assert not {"高利", "小売"} & set(options_of(question)[1]), question


def test_listening_skips_kana_words_and_expressions(session, client):
    for surface, reading in (("工場", "こうじょう"), ("故障", "こしょう"), ("向上", "こうじょう"), ("高所", "こうしょ")):
        add_word(session, surface, reading)
    add_word(session, "とっくに", "とっくに")
    as_expression(session, add_word(session, "〜に限る", "にかぎる"))
    surfaces = {question["surface"] for question in ask_all(client, "listening")}
    assert "とっくに" not in surfaces and "〜に限る" not in surfaces


# 붙는 꼴


def expression(session, surface, reading, gloss, pattern):
    return as_expression(session, add_word(session, surface, reading, (gloss,), pattern=pattern))


def test_pattern_key():
    assert pattern_key("동사 ない형 (する → せざる)") == pattern_key("동사 ない형") == "동사ない형"
    assert pattern_key("명사 + の（雨の）") == "명사+の"
    assert pattern_forms("명사, 동사 사전형 (する → するに限る)") == {"명사", "동사사전형"}
    assert pattern_shown("동사 ない형 (する → せざる (古))") == "동사 ない형"


def test_pattern_needs_four_expressions_with_distinct_patterns(session, client):
    expression(session, "〜ざるを得ない", "ざるをえない", "하지 않을 수 없다", "동사 ない형 (する → せざる)")
    expression(session, "〜に限る", "にかぎる", "~이 최고다", "명사")
    expression(session, "〜に越したことはない", "にこしたことはない", "~보다 나은 것은 없다", "い형용사 사전형")
    # 붙는 꼴이 없는 표현, 표현이 아닌 단어의 붙는 꼴, 처리 중인 표현은 세지 않는다.
    expression(session, "足を引っ張る", "あしをひっぱる", "발목을 잡다", None)
    add_word(session, "工場", "こうじょう", pattern="동사 て형")
    expression(session, "〜かねる", "かねる", "~하기 어렵다", "동사 ます형").agent_done = False
    session.commit()
    # 괄호 속의 예만 다른 꼴은 같은 꼴이다. 서로 다른 꼴이 셋뿐이라 아직 낼 수 없다.
    same = expression(session, "〜ないわけにはいかない", "ないわけにはいかない", "~하지 않을 수 없다", "동사 ない형")
    assert askable(client, "pattern") == 0
    assert ask(client, "pattern") == {"questions": [], "remaining": 0}

    expression(session, "〜まじき", "まじき", "~해서는 안 될", "동사 사전형 (する → すまじき)")
    assert askable(client, "pattern") == 5
    # 꼴이 하나라도 겹치는 것은 서로의 오답이 되지 않는다. 〜に限る(명사)에 `명사, 동사 ます형`을 내지 않는다.
    expression(session, "〜がてら", "がてら", "~하는 김에", "명사, 동사 ます형")
    assert askable(client, "pattern") == 6
    questions = repeat(client, "pattern", times=12)
    assert {question["surface"] for question in questions} == {
        "〜ざるを得ない", "〜に限る", "〜に越したことはない", "〜ないわけにはいかない", "〜まじき", "〜がてら",
    }
    for question in questions:
        right, wrong = options_of(question)
        keys = [pattern_key(option) for option in question["options"]]
        assert len(set(keys)) == 4, question
        # 정답과 꼴이 하나라도 겹치는 것은 오답이 아니다.
        assert all(not pattern_forms(option) & pattern_forms(right) for option in wrong), question
        assert question["glosses"]
        # 보기에는 괄호 속의 예가 없다. 표제와 글자가 겹쳐 정답을 알려 줄 수 있다.
        assert not any("(" in option for option in question["options"]), question
        if question["word_id"] == same.id:
            assert right == "동사 ない형" and "동사 ない형" not in wrong
    by_surface = {question["surface"]: question for question in questions}
    assert "명사, 동사 ます형" not in by_surface["〜に限る"]["options"]
    assert "명사" not in by_surface["〜がてら"]["options"]


# 기록과 다시 풀기


def test_new_types_are_counted_missed_and_retried(session, client):
    words = {surface: add_word(session, surface, reading, (gloss,)) for surface, reading, gloss in (
        ("工場", "こうじょう", "공장"), ("故障", "こしょう", "고장"), ("向上", "こうじょう", "향상"), ("高所", "こうしょ", "고소"),
        ("校長", "こうちょう", "교장"), ("雑巾", "ぞうきん", "걸레"),
    )}
    example(session, words["雑巾"], "汚れた床を雑巾で拭いた。", "雑巾")
    patterns = [
        expression(session, surface, reading, "뜻", pattern) for surface, reading, pattern in (
            ("〜ざるを得ない", "ざるをえない", "동사 ない형"), ("〜に限る", "にかぎる", "명사"),
            ("〜まじき", "まじき", "동사 사전형"), ("〜かねる", "かねる", "동사 ます형"),
        )
    ]
    assert answer(client, words["工場"], "listening", False, "向上").status_code == 204
    assert answer(client, words["雑巾"], "arrange", False, "床を / 汚れた / 雑巾で / 拭いた。").status_code == 204
    assert answer(client, patterns[0], "pattern", False, "명사").status_code == 204
    assert answer(client, patterns[1], "pattern", True, "명사").status_code == 204
    tally = client.get("/api/quiz/tally").json()["types"]
    assert tally["listening"] == {"asked": 1, "right": 0} and tally["pattern"] == {"asked": 2, "right": 1}
    items = client.get("/api/quiz/misses").json()["items"]
    assert {(item["word"]["surface"], item["type"], item["picked"]) for item in items} == {
        ("工場", "listening", "向上"), ("雑巾", "arrange", "床を / 汚れた / 雑巾で / 拭いた。"),
        ("〜ざるを得ない", "pattern", "명사"),
    }
    batch = ask(client, "retry")
    by_type = {question["type"]: question for question in batch["questions"]}
    assert set(by_type) == {"listening", "arrange", "pattern"}
    assert by_type["arrange"]["pieces"] and by_type["arrange"]["options"] == ["汚れた床を雑巾で拭いた。"]
    assert options_of(by_type["pattern"])[0] == "동사 ない형"
    assert options_of(by_type["listening"])[0] == "工場"
    # 다시 맞히면 내려간다.
    answer(client, words["雑巾"], "arrange", True, "汚れた床を雑巾で拭いた。")
    assert {item["type"] for item in client.get("/api/quiz/misses").json()["items"]} == {"listening", "pattern"}


# 오늘의 복습


def test_review_mixes_the_new_types_and_leaves_out_what_the_screen_cannot_ask(session, client, monkeypatch):
    from test_api_quiz_review import DAY, Clock
    from yomori.api import quiz_review

    clock = Clock(DAY)
    monkeypatch.setattr(quiz_review, "clock", clock)
    words = {surface: add_word(session, surface, reading, (gloss,)) for surface, reading, gloss in (
        ("工場", "こうじょう", "공장"), ("故障", "こしょう", "고장"), ("向上", "こうじょう", "향상"), ("高所", "こうしょ", "고소"),
        ("校長", "こうちょう", "교장"), ("雑巾", "ぞうきん", "걸레"),
    )}
    example(session, words["雑巾"], "汚れた床を雑巾で拭いた。", "雑巾")
    patterns = [
        expression(session, surface, reading, "뜻", pattern) for surface, reading, pattern in (
            ("〜ざるを得ない", "ざるをえない", "동사 ない형"), ("〜に限る", "にかぎる", "명사"),
            ("〜まじき", "まじき", "동사 사전형"), ("〜かねる", "かねる", "동사 ます형"),
        )
    ]
    for word in [*words.values(), *patterns]:
        assert answer(client, word, "meaning", True).status_code == 204
    clock.after(1)
    seen = {question["type"] for _ in range(40) for question in ask(client, "review")["questions"]}
    assert {"listening", "arrange", "pattern"} <= seen
    without = {question["type"] for _ in range(40) for question in ask(client, "review", without=["listening"])["questions"]}
    assert "listening" not in without and {"arrange", "pattern"} <= without
    assert client.post("/api/quiz", json={"type": "review", "without": ["speaking"]}).status_code == 400
    assert client.post("/api/quiz", json={"type": "review", "without": "listening"}).status_code == 400


def test_review_can_ask_blank_and_underline_with_the_example_the_maker_chose(session, client, monkeypatch):
    """27(복습)과 29(예문 여럿)가 만난 곳. 빈칸과 밑줄은 예문을 고른 단어의 사본으로 문제를 낸다."""
    from test_api_quiz_review import DAY, Clock
    from yomori.api import quiz_review

    clock = Clock(DAY)
    monkeypatch.setattr(quiz_review, "clock", clock)
    words = [add_word(session, surface, reading, (gloss,), pos="명사") for surface, reading, gloss in (
        ("工場", "こうじょう", "공장"), ("学校", "がっこう", "학교"), ("病院", "びょういん", "병원"), ("会社", "かいしゃ", "회사"),
        ("公園", "こうえん", "공원"), ("市場", "いちば", "시장"),
    )]
    example(session, words[0], "父は工場で働いている。", "工場", korean="아버지는 공장에서 일한다.")
    for word in words:
        assert answer(client, word, "meaning", True).status_code == 204
    clock.after(1)
    assert client.get("/api/quiz/types").json()["askable"]["blank"] == 1
    kinds = set()
    for _ in range(30):
        response = client.post("/api/quiz", json={"type": "review"})
        assert response.status_code == 200, response.text
        for question in response.json()["questions"]:
            kinds.add(question["type"])
            if question["type"] == "blank":
                assert question["sentence"]["form"] == "工場"
    assert "blank" in kinds

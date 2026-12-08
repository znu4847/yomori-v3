from datetime import timedelta

import pytest
from sqlalchemy import func, select, update

from test_agent_queue import add_task, claim, client, clock, word_with_glosses  # noqa: F401
from test_import_run import notes, write  # noqa: F401
from yomori.agent import example as agent_example
from yomori.agent.example import align_reading, conjugates, reading_stem, resolve, surface_stem
from yomori.agent.kinds import OutputError
from yomori.agent.prompts import build_prompt, reasoning
from yomori.config import get_settings
from yomori.importer import example as importer_example
from yomori.importer.example import enqueue_examples, estimate_tokens, row_hash, waiting_words, word_hash
from yomori.importer.run import run_import
from yomori.models import Example, Intake, Run, Task, Word, WordGloss

KANAN = {
    "sentence": "諸般の事情を勘案して、日程を決めた。", "reading": "しょはんのじじょうをかんあんして、にっていをきめた。",
    "korean": "여러 사정을 감안해서 일정을 정했다.", "form": "勘案", "unsure": False,
}


def row(surface, reading, *glosses, pos="명사"):
    return {"surface": surface, "reading": reading, "glosses": list(glosses), "pos": pos}


def example_task(session, *words, **fields):
    """넣기가 올린 것과 같은 모양의 작업을 만든다."""
    session.flush()
    examples = importer_example.examples_of(session, [word.id for word in words])
    rows = [(word.id, importer_example.example_row(word, [
        gloss for gloss in session.scalars(
            select(WordGloss.gloss).where(WordGloss.word_id == word.id).order_by(WordGloss.position)
        )
    ], examples=examples.get(word.id, ()))) for word in words]
    (ids, payload), = importer_example.example_batches(rows, size=len(rows))
    return add_task(session, "example", payload=payload, target={"word": ids}, **fields)


def send(client, task, *answers, tokens=100):
    """단어마다 답 하나. 줄의 차례대로 ref를 붙인다."""
    return send_refs(client, task, *enumerate(answers, 1), tokens=tokens)


def send_refs(client, task, *answers, tokens=100):
    """(ref, 답)의 목록으로 답한다. 한 단어에 여럿을 줄 때 쓴다."""
    assert claim(client, kinds=["example"])["task"]["id"] == task.id
    output = {"examples": [{"ref": ref, **answer} for ref, answer in answers]}
    return client.post(f"/api/agent/tasks/{task.id}/result", json={"output": output, "tokens": tokens})


def said(surface, reading, tail, tail_reading, korean="뜻이다."):
    """그 단어 뒤에 말을 붙인 문장 하나의 답."""
    return {"sentence": surface + tail, "reading": reading + tail_reading, "korean": korean, "form": surface, "unsure": False}


def give(session, word, *sentences, **fields):
    """지금의 값으로 쓴 에이전트의 예문을 단어에 붙인다(수에 든다)."""
    glosses = list(session.scalars(select(WordGloss.gloss).where(WordGloss.word_id == word.id).order_by(WordGloss.position)))
    source_hash = word_hash(word.surface, word.reading, glosses)
    rows = [Example(word=word, sentence=sentence, reading="-", korean="-", form=word.surface, written_by="에이전트",
                    source_hash=source_hash, **fields) for sentence in sentences]
    session.add_all(rows)
    session.commit()
    return rows


def sentences(session):
    """단어마다의 예문의 문장. 단어 상세와 같은 차례다."""
    session.expire_all()
    found = {}
    for row in session.scalars(select(Example).order_by(Example.note_order.is_(None), Example.note_order, Example.id)):
        found.setdefault(row.word.surface, []).append(row.sentence)
    return found


def examples(session):
    session.expire_all()
    return {
        row.word.surface: (row.sentence, row.reading, row.korean, row.form, row.written_by, row.unsure)
        for row in session.scalars(select(Example).order_by(Example.id))
    }


def example_tasks(session, *statuses):
    session.expire_all()
    return list(session.scalars(
        select(Task).where(Task.kind == "example", Task.status.in_(statuses or ("대기",))).order_by(Task.id)
    ))


# 읽기를 문장에 대어 보기

def test_reading_is_matched_against_the_sentence():
    assert align_reading(KANAN["sentence"], KANAN["reading"]) == KANAN["reading"]
    # 문장 부호와 공백은 빼고 본다. 읽기의 것은 적어 온 그대로 둔다.
    assert align_reading("午前、九時に「開く」。", "ごぜんくじに ひらく") == "ごぜんくじに ひらく"
    # 숫자와 々, ヶ는 한자처럼 읽기가 따로 있다.
    assert align_reading("3ヶ月で人々が戻った。", "さんかげつでひとびとがもどった。") == "さんかげつでひとびとがもどった。"
    # 문장의 가타카나를 히라가나로 적어 온 것은 문장의 글자로 되돌린다.
    assert align_reading("彼女は毎晩、ピアノを弾く。", "かのじょはまいばん、ぴあのをひく。") == "かのじょはまいばん、ピアノをひく。"
    assert align_reading("コーヒーを飲む。", "コーヒーをのむ。") == "コーヒーをのむ。"
    # 같은 소리가 한자의 읽기에도 있을 때, 가나의 자리만 문장의 글자가 된다.
    assert align_reading("時にトキが鳴く。", "ときにときがなく。") == "ときにトキがなく。"


@pytest.mark.parametrize("sentence, reading, message", [
    ("日程を決めた。", "にっていきめた。", "읽기가 문장과 맞지 않는다"),       # 조사가 빠졌다
    ("日程を決めた。", "にっていをきまった。", "읽기가 문장과 맞지 않는다"),    # 보내는 가나가 다르다
    ("日程を決めた。", "にっていをきめたよ。", "읽기가 문장과 맞지 않는다"),    # 문장에 없는 말이 붙었다
    ("日程を決めた。", "にっていを", "읽기가 문장과 맞지 않는다"),
    ("日程を決めた。", "", "읽기가 문장과 맞지 않는다"),
    ("日程を決めた。", "日程をきめた。", "읽기에 가나가 아닌 글자가 있다"),
    ("日程を決めた。", "nitteiをきめた。", "읽기에 가나가 아닌 글자가 있다"),
])
def test_reading_that_does_not_fit_the_sentence(sentence, reading, message):
    with pytest.raises(ValueError, match=message):
        align_reading(sentence, reading)


def test_stem_is_what_conjugation_leaves():
    assert conjugates("明ける", "동사, 자동사") and conjugates("高い", "い형용사") and conjugates("保する", "する동사, 타동사")
    # 사전에 없어 품사가 빈 말은 히라가나로 끝나면 활용할 수 있다고 본다.
    assert conjugates("懲らしめる", "") and conjugates("懲らしめる", None)
    assert not conjugates("勘案", "명사, する동사") and not conjugates("静か", "な형용사") and not conjugates("更に", "부사")
    assert not conjugates("ピアノ", "") and not conjugates("", "동사")
    # 웹에서 확인한 단어의 품사는 에이전트가 쓴 글이다. 이름에 "동사"가 든 것과 "형용사"는 활용한다.
    assert conjugates("懲りる", "자동사") and conjugates("気怠い", "형용사") and conjugates("懲らす", "5단 동사")
    assert not conjugates("静か", "な형용사") and not conjugates("大いに", "부사")
    assert [surface_stem(surface) for surface in ("明ける", "行く", "高い", "察する", "感ずる", "来る", "する", "くる")] == [
        "明け", "行", "高", "察", "感", "来", "", "",
    ]
    assert reading_stem("かんずる", "感ずる") == "かん" and reading_stem("くる", "来る") == "" and reading_stem("あける", "明ける") == "あけ"


# 답 하나를 입력의 줄에 대어 보기

def test_form_of_a_word_that_does_not_conjugate_is_its_surface():
    # 답의 form이 길거나 틀려도 표기를 적는다.
    assert resolve(row("勘案", "かんあん", "감안"), {**KANAN, "form": "勘案して"}) == (KANAN["reading"], "勘案", False)
    soldiers = {"sentence": "兵士たちは国境を守っている。", "reading": "へいしたちはこっきょうをまもっている。",
                "korean": "병사들은 국경을 지키고 있다.", "form": "兵士たち", "unsure": False}
    assert resolve(row("兵士", "へいし", "병사"), soldiers)[1] == "兵士"
    quiet = {"sentence": "静かな部屋で本を読む。", "reading": "しずかなへやでほんをよむ。", "korean": "뜻", "form": "静かな", "unsure": False}
    assert resolve(row("静か", "しずか", "조용함", pos="な형용사"), quiet)[1] == "静か"
    # 표기 둘을 가운뎃점으로 이어 적은 단어는 어느 한쪽이면 된다.
    either = {"sentence": "電車か、将又バスで行くか迷う。", "reading": "でんしゃか、はたまたバスでいくかまよう。",
              "korean": "뜻", "form": "将又", "unsure": False}
    assert resolve(row("将亦・将又", "はたまた", "또는", pos=""), either)[1] == "将又"


def test_form_of_a_word_that_conjugates_starts_with_its_stem():
    opened = {"sentence": "夜が明けた。", "reading": "よがあけた。", "korean": "날이 밝았다.", "form": "明けた", "unsure": False}
    verb = row("明ける", "あける", "밝다", pos="동사, 자동사")
    assert resolve(verb, opened) == ("よがあけた。", "明けた", False)
    felt = {"sentence": "深い責任を感じた。", "reading": "ふかいせきにんをかんじた。", "korean": "뜻", "form": "感じた", "unsure": False}
    assert resolve(row("感ずる", "かんずる", "느끼다", pos="동사, 타동사"), felt)[1] == "感じた"
    came = {"sentence": "春が来た。", "reading": "はるがきた。", "korean": "봄이 왔다.", "form": "来た", "unsure": False}
    assert resolve(row("来る", "くる", "오다", pos="동사, 자동사"), came)[1] == "来た"
    with pytest.raises(ValueError, match="문장에 없다"):
        resolve(verb, {**opened, "form": "明ける"})
    with pytest.raises(ValueError, match="활용한 꼴이 아니다"):
        resolve(verb, {**opened, "form": "夜"})
    # 앞부분 뒤는 활용 어미뿐이어야 한다. 行く에 行動을 댄 것은 그 단어가 없는 문장이다.
    with pytest.raises(ValueError, match=r"form\(行動\)이 行く의 활용한 꼴이 아니다"):
        resolve(row("行く", "いく", "가다", pos="동사"), {"sentence": "新しい行動を起こした。", "reading": "あたらしいこうどうをおこした。",
                                                        "korean": "새 행동을 시작했다.", "form": "行動", "unsure": False})
    # 활용하지 않고 뒤에 말이 붙은 꼴은 표기만 적는다.
    prayed = {"sentence": "村人は雨乞いをした。", "reading": "むらびとはあまごいをした。", "korean": "뜻", "form": "雨乞いをした", "unsure": False}
    assert resolve(row("雨乞い", "あまごい", "기우제", pos="명사, する동사"), prayed)[1] == "雨乞い"
    with pytest.raises(ValueError, match="문장에 없다"):
        resolve(verb, {**opened, "form": ""})
    with pytest.raises(ValueError, match="비어 있다"):
        resolve(verb, {**opened, "korean": ""})


def test_sentence_must_hold_the_word_and_its_reading():
    kanan = row("勘案", "かんあん", "감안")
    with pytest.raises(ValueError, match="문장에 勘案가 없다"):
        resolve(kanan, {**KANAN, "sentence": "諸般の事情を考慮して、日程を決めた。"})
    # 가나로 풀어 쓴 것도 그 단어가 없는 것이다.
    with pytest.raises(ValueError, match="문장에 勘案가 없다"):
        resolve(kanan, {**KANAN, "sentence": "諸般の事情をかんあんして、日程を決めた。"})
    # 표기는 있는데 다른 읽기로 읽은 문장이다.
    spicy = {"sentence": "辛い料理が好きだ。", "reading": "からいりょうりがすきだ。", "korean": "뜻", "form": "辛い", "unsure": False}
    assert resolve(row("辛い", "からい", "맵다", pos="い형용사"), spicy)[1] == "辛い"
    with pytest.raises(ValueError, match=r"그 단어의 읽기\(つらい\)로 읽히지 않는다"):
        resolve(row("辛い", "つらい", "괴롭다", pos="い형용사"), spicy)
    # 그 단어의 자리가 그 단어의 읽기로 읽혀야 한다. 문장 어딘가에 그 소리가 있는 것으로는 안 된다.
    opened = {"sentence": "ドアを静かに開いた。", "reading": "ドアをしずかにひらいた。", "korean": "문을 조용히 열었다.", "form": "開いた", "unsure": False}
    with pytest.raises(ValueError, match=r"그 단어의 읽기\(あく\)로 읽히지 않는다"):
        resolve(row("開く", "あく", "열리다", pos="동사, 자동사"), opened)
    assert resolve(row("開く", "ひらく", "열다", pos="동사, 타동사"), opened)[1:] == ("開いた", False)
    edge = {"sentence": "道の端を歩く。", "reading": "みちのはしをあるく。", "korean": "길가를 걷는다.", "form": "端", "unsure": False}
    with pytest.raises(ValueError, match="읽히지 않는다"):
        resolve(row("端", "は", "끝"), edge)
    assert resolve(row("端", "はし", "끝"), edge)[2] is False
    # 화면이 표시하는 곳은 처음 나오는 곳이다. 그 자리의 읽기를 본다.
    with pytest.raises(ValueError, match="읽히지 않는다"):
        resolve(row("国", "くに", "나라"), {"sentence": "外国から国に帰った。", "reading": "がいこくからくににかえった。",
                                          "korean": "외국에서 나라로 돌아왔다.", "form": "国", "unsure": False})
    # 품사가 없는 단어는 그 읽기가 사전에 없다. 노트의 읽기가 틀린 것일 수 있어서, 다른 읽기로 쓴 예문도 넣는다.
    # 에이전트가 알리지 않았어도 확신하지 못한 것으로 적는다.
    abandoned = {"sentence": "駅の近くで捨子が保護された。", "reading": "えきのちかくですてごがほごされた。",
                 "korean": "뜻", "form": "捨子", "unsure": True}
    wrong = row("捨子", "すてこ", "버린 아이", pos="")
    assert resolve(wrong, abandoned) == (abandoned["reading"], "捨子", True)
    assert resolve(wrong, {**abandoned, "unsure": False}) == (abandoned["reading"], "捨子", True)
    # 품사가 적힌 단어는 그 표기와 읽기가 사전에 있다. 확신하지 못했다고 해도 다른 읽기로 쓴 것은 넣지 않는다.
    big = {"sentence": "大手の会社が新しい店を開いた。", "reading": "おおてのかいしゃがあたらしいみせをひらいた。",
           "korean": "대기업이 새 가게를 열었다.", "form": "大手", "unsure": True}
    with pytest.raises(ValueError, match=r"그 단어의 읽기\(おおで\)로 읽히지 않는다"):
        resolve(row("大手", "おおで", "활개"), big)
    assert resolve(row("大手", "おおで", "활개", pos=""), big)[1:] == ("大手", True)
    # 다른 나라의 글자가 섞인 문장, 한글이 없는 뜻은 넣지 않는다. 로마자와 숫자는 된다.
    with pytest.raises(ValueError, match="문장에 일본어가 아닌 글자가 있다: ખર્ચ"):
        resolve(row("工夫", "くふう", "궁리"), {"sentence": "ખર્ચを減らす工夫が必要だ。", "reading": "ひようをへらすくふうがひつようだ。",
                                              "korean": "비용을 줄일 궁리가 필요하다.", "form": "工夫", "unsure": False})
    with pytest.raises(ValueError, match="문장에 일본어가 아닌 글자가 있다: 감안"):
        resolve(row("勘案", "かんあん", "감안"), {**KANAN, "sentence": "諸般の事情を勘案(감안)して、日程を決めた。"})
    with pytest.raises(ValueError, match="한국어 뜻에 한글이 없다"):
        resolve(row("勘案", "かんあん", "감안"), {**KANAN, "korean": "諸般の事情を勘案した。"})
    # 기호와 문장 부호는 된다.
    for sentence, reading in (("売上が10％増えた。", "うりあげがじゅっぱーせんとふえた。"), ("売上は〔前年比〕5／3だ。", "うりあげは〔ぜんねんひ〕ごぶんのさんだ。")):
        assert resolve(row("売上", "うりあげ", "매출"), {"sentence": sentence, "reading": reading, "korean": "매출", "form": "売上", "unsure": False})[1] == "売上"
    # 가타카나 낱말의 가운뎃점은 표기 둘을 이은 것이 아니다.
    case = {"sentence": "対応はケース・バイ・ケースだ。", "reading": "たいおうはケース・バイ・ケースだ。", "korean": "대응은 경우에 따라 다르다.",
            "form": "ケース", "unsure": False}
    assert resolve(row("ケース・バイ・ケース", "けーすばいけーす", "경우에 따라 다름"), case)[1] == "ケース・バイ・ケース"
    shirt = {"sentence": "Tシャツを2枚買った。", "reading": "ティーシャツをにまいかった。", "korean": "티셔츠를 두 장 샀다.", "form": "枚", "unsure": False}
    assert resolve(row("枚", "まい", "장"), shirt) == ("ティーシャツをにまいかった。", "枚", False)
    # 가타카나로 적은 읽기는 히라가나로 바꿔서 견준다.
    tomorrow = {"sentence": "明日は休みだ。", "reading": "あしたはやすみだ。", "korean": "뜻", "form": "明日", "unsure": False}
    assert resolve(row("明日", "アシタ", "내일"), tomorrow)[1] == "明日"


# 큐로 온 답의 모양 검사

@pytest.mark.parametrize("broken, message", [
    ({"examples": []}, "입력의 단어가 모두 있지 않다"),
    ({"words": []}, "키가"),
    # 예문이 없는 단어는 셋을 달라 한다. 넷은 모양이 틀린 것이다.
    ({"examples": [{"ref": 1, **KANAN}] * 4}, "ref 1의 예문이 count보다 많다"),
    ({"examples": [{"ref": 2, **KANAN}]}, "ref가 입력에 없다"),
    ({"examples": [{"ref": 1, **{**KANAN, "unsure": "false"}}]}, "unsure가 참거짓이 아니다"),
    ({"examples": [{"ref": 1, **{**KANAN, "reading": None}}]}, "reading가 글이 아니다"),
    ({"examples": [{"ref": 1, **KANAN, "note": ""}]}, "키가"),
    ({"examples": [{key: value for key, value in KANAN.items() if key != "form"} | {"ref": 1}]}, "키가"),
    ({"examples": "없음"}, "배열이 아니다"),
])
def test_wrong_shape_goes_back_to_the_queue(session, client, broken, message):
    word = word_with_glosses(session, "감안", surface="勘案", reading="かんあん", pos="명사, する동사", agent_done=True)
    task = example_task(session, word)
    assert claim(client, kinds=["example"])["task"]["id"] == task.id
    response = client.post(f"/api/agent/tasks/{task.id}/result", json={"output": broken, "tokens": 70})
    assert response.status_code == 400 and message in response.json()["message"], response.json()
    session.expire_all()
    assert (task.status, task.attempts, task.tokens) == ("대기", 1, 70)
    assert examples(session) == {} and word.agent_done


def test_text_that_cannot_be_stored_is_a_wrong_shape(session):
    word = word_with_glosses(session, "감안", surface="勘案", reading="かんあん")
    task = example_task(session, word)
    # 짝 없는 서러게이트가 든 글은 넣다가 오류가 난다. 주소로는 보낼 수 없어 검사를 바로 부른다.
    with pytest.raises(OutputError, match="korean가 글이 아니다"):
        agent_example.check(task, {"examples": [{"ref": 1, **{**KANAN, "korean": "\ud800"}}]})
    agent_example.check(task, {"examples": [{"ref": 1, **KANAN}]})


EXPLAINED = {"sentence": "先生が説明した。", "reading": "せんせいがせつめいした。", "korean": "선생님이 설명했다.", "form": "説明", "unsure": False}


@pytest.mark.parametrize("change, said", [
    ({"sentence": "日程を決めた。", "reading": "にっていをきめた。"}, "문장에 勘案가 없다"),
    ({"reading": "しょはんのじじょうをかんあんして"}, "읽기가 문장과 맞지 않는다"),
    ({"reading": KANAN["reading"].replace("にってい", "日程")}, "읽기에 가나가 아닌 글자가 있다: 日程"),
    ({"reading": KANAN["reading"].replace("かんあん", "こうりょ")}, "읽히지 않는다"),
    ({"sentence": KANAN["sentence"].replace("事情", "事情(사정)")}, "일본어가 아닌 글자"),
    ({"sentence": KANAN["sentence"].replace("日程", " にってい")}, "띄어 쓴 곳이 있다"),
    ({"korean": "  "}, "비어 있다"),
    ({"sentence": " ", "reading": ""}, "비어 있다"),
])
def test_example_that_does_not_fit_is_left_out_and_the_rest_goes_in(session, client, change, said):
    kanan = word_with_glosses(session, "감안", surface="勘案", reading="かんあん", pos="명사, する동사", agent_done=True)
    other = word_with_glosses(session, "설명", surface="説明", reading="せつめい", agent_done=True)
    # 둘 다 예문이 둘 있어 하나씩을 달라 한다.
    give(session, kanan, "勘案した。", "勘案する。")
    give(session, other, "説明が長い。", "説明を聞く。")
    task = example_task(session, kanan, other)
    assert [item["count"] for item in task.input["words"]] == [1, 1]
    # 어긋난 예문 하나 때문에 묶음을 다시 시키지 않는다. 그 예문만 넣지 않는다.
    assert send(client, task, {**KANAN, **change}, EXPLAINED).json() == {"status": "끝남"}
    assert sentences(session) == {"勘案": ["勘案した。", "勘案する。"], "説明": ["説明が長い。", "説明を聞く。", EXPLAINED["sentence"]]}
    assert (task.status, task.attempts) == ("끝남", 0)
    (word_id, reason), = agent_example.rejected(task)
    assert word_id == kanan.id and said in reason
    # 넣지 않은 단어는 예문이 없는 채로 남아 다음에 다시 올라간다.
    assert [word_id for word_id, _ in waiting_words(session)] == [kanan.id]


def test_word_is_not_asked_more_than_three_times_for_the_same_values(session, client):
    kanan = word_with_glosses(session, "감안", surface="勘案", reading="かんあん", agent_done=True)
    wrong = {**KANAN, "sentence": "日程を決めた。", "reading": "にっていをきめた。"}
    for asked in range(1, 4):
        assert enqueue_examples(session, [kanan]) == 1
        session.commit()
        task, = example_tasks(session)
        assert send(client, task, wrong).status_code == 200
        assert examples(session) == {}
    # 세 번 물어 세 번 어긋났다. 넣을 때마다 다시 묻지 않는다.
    assert waiting_words(session) == [] and enqueue_examples(session, [kanan]) == 0
    # 뜻이 달라지면 다른 값이다. 다시 묻는다.
    session.add(WordGloss(word=kanan, position=2, gloss="고려", written_by="옮겨 적음"))
    session.commit()
    assert [word_id for word_id, _ in waiting_words(session)] == [kanan.id]


# 결과 넣기

def test_result_writes_the_examples_each_word_asked_for(session, client):
    kanan = word_with_glosses(session, "감안", "고려", surface="勘案", reading="かんあん", pos="명사, する동사", agent_done=True)
    piano = word_with_glosses(session, "연주하다", surface="弾く", reading="ひく", pos="동사, 타동사", agent_done=True)
    task = example_task(session, kanan, piano)
    # 예문이 없는 단어는 셋을 달라 한다.
    assert task.input == {"words": [
        {"ref": 1, "surface": "勘案", "reading": "かんあん", "glosses": ["감안", "고려"], "pos": "명사, する동사", "count": 3, "existing": []},
        {"ref": 2, "surface": "弾く", "reading": "ひく", "glosses": ["연주하다"], "pos": "동사, 타동사", "count": 3, "existing": []},
    ]}
    played = {"sentence": " 彼女は毎晩、ピアノを弾いた。 ", "reading": "かのじょは まいばん、ぴあのをひいた。",
              "korean": "그녀는  매일 밤 피아노를 쳤다.", "form": "弾いた", "unsure": True}
    costs = said("勘案", "かんあん", "の上で決める。", "のうえできめる。", "감안한 뒤에 정한다.")
    # 셋보다 적게 와도 모양이 틀린 것이 아니다. 받은 만큼 넣는다.
    assert send_refs(client, task, (1, {**KANAN, "form": "勘案して"}), (2, played), (1, costs)).json() == {"status": "끝남"}
    assert examples(session)["弾く"] == (
        # 글은 다듬어 넣는다. 읽기는 띄어 쓰지 않고, 문장의 가타카나를 되살린다.
        "彼女は毎晩、ピアノを弾いた。", "かのじょはまいばん、ピアノをひいた。", "그녀는 매일 밤 피아노를 쳤다.", "弾いた", "에이전트", True,
    )
    assert sentences(session) == {"勘案": [KANAN["sentence"], costs["sentence"]], "弾く": ["彼女は毎晩、ピアノを弾いた。"]}
    saved = session.scalars(select(Example).order_by(Example.id)).first()
    assert saved.source_hash == word_hash("勘案", "かんあん", ["감안", "고려"]) and not saved.edited and saved.form == "勘案"
    # 모자라게 온 것은 받지 못한 것으로 센다. 다음 넣기에서 모자란 만큼을 다시 묻는다.
    assert agent_example.rejected(task) == [
        (kanan.id, "예문 3개를 달라 했는데 2개가 왔다"), (piano.id, "예문 3개를 달라 했는데 1개가 왔다"),
    ]
    assert [(word_id, row["count"], row["existing"]) for word_id, row in waiting_words(session)] == [
        (kanan.id, 1, [KANAN["sentence"], costs["sentence"]]), (piano.id, 2, ["彼女は毎晩、ピアノを弾いた。"]),
    ]
    # 단어 상세가 예문을 준다. 없는 단어는 빈 배열이다.
    assert client.get(f"/api/words/{kanan.id}").json()["examples"][0] == {
        "sentence": KANAN["sentence"], "reading": KANAN["reading"], "korean": KANAN["korean"], "form": "勘案",
        "written_by": "에이전트", "unsure": False,
    }
    other = word_with_glosses(session, "설명", surface="説明", reading="せつめい")
    assert client.get(f"/api/words/{other.id}").json()["examples"] == []


def test_result_keeps_what_counts_and_fills_only_what_is_missing(session, client):
    def word(surface, reading):
        return word_with_glosses(session, "뜻", surface=surface, reading=reading, pos="명사", agent_done=True)

    empty, mine, stale, twice, filled = (
        word("説明", "せつめい"), word("明日", "あした"), word("勘案", "かんあん"), word("返事", "へんじ"), word("工夫", "くふう"),
    )
    # 노트의 예문, 내가 쓴 예문, 내가 고친 에이전트의 예문은 수에 들고 덮이지 않는다.
    session.add_all([
        Example(word=mine, sentence="明日のメモ。", reading="", korean="-", form="明日", written_by="나", note_order=1),
        Example(word=mine, sentence="明日の予定。", reading="-", korean="-", form="明日", written_by="나"),
    ])
    give(session, mine, "明日は休む。", edited=True)
    # 낡은 것(쓴 뒤에 뜻이 바뀐 에이전트의 예문)은 수에 들지 않고, 새 예문이 그것부터 바꾼다.
    old, = give(session, stale, "옛 문장")
    old.source_hash = "다른 값"
    session.commit()
    give(session, stale, "勘案した。")
    give(session, twice, "返事が来た。")
    give(session, filled, "工夫した。")
    task = example_task(session, empty, mine, stale, twice, filled)
    assert [(item["count"], item["existing"]) for item in task.input["words"]] == [
        (3, []), (0, ["明日のメモ。", "明日の予定。", "明日は休む。"]), (2, ["勘案した。"]), (2, ["返事が来た。"]), (2, ["工夫した。"]),
    ]
    # 큐가 내줄 때 다시 맞춘다. 다 찬 단어도 하나는 묻는다(줄을 빼면 ref가 어긋난다). 넣을 때 모자란 만큼만 넣는다.
    assert claim(client, kinds=["example"])["task"]["input"]["words"][1]["count"] == 1
    # 받아 간 사이에 내가 예문을 하나 더 썼다. 넣을 때 다시 센다.
    session.add(Example(word=filled, sentence="工夫が要る。", reading="-", korean="-", form="工夫", written_by="나"))
    session.commit()
    output = {"examples": [{"ref": ref, **answer} for ref, answer in [
        (1, said("説明", "せつめい", "した。", "した。")), (1, said("説明", "せつめい", "が長い。", "がながい。")),
        (1, said("説明", "せつめい", "を聞く。", "をきく。")),
        (2, said("明日", "あした", "は晴れ。", "ははれ。")),
        (3, said("勘案", "かんあん", "の上で。", "のうえで。")), (3, said("勘案", "かんあん", "すべきだ。", "すべきだ。")),
        # 이미 있는 문장은 넣지 않는다.
        (4, said("返事", "へんじ", "が来た。", "がきた。")), (4, said("返事", "へんじ", "を書く。", "をかく。")),
        (5, said("工夫", "くふう", "を凝らす。", "をこらす。")), (5, said("工夫", "くふう", "が光る。", "がひかる。")),
    ]]}
    assert client.post(f"/api/agent/tasks/{task.id}/result", json={"output": output, "tokens": 9}).json() == {"status": "끝남"}
    assert sentences(session) == {
        "説明": ["説明した。", "説明が長い。", "説明を聞く。"],
        "明日": ["明日のメモ。", "明日の予定。", "明日は休む。"],
        # 낡은 예문의 자리(id)에 새 예문이 들어갔다.
        "勘案": ["勘案の上で。", "勘案した。", "勘案すべきだ。"],
        "返事": ["返事が来た。", "返事を書く。"],
        "工夫": ["工夫した。", "工夫が要る。", "工夫を凝らす。"],
    }
    assert session.get(Example, old.id).sentence == "勘案の上で。"
    assert (twice.id, "이미 있는 예문과 같은 문장이다") in agent_example.rejected(task)


def test_answers_for_the_same_word_must_differ():
    one = said("説明", "せつめい", "した。", "した。")
    accepted, reasons = agent_example.judge(row("説明", "せつめい", "설명") | {"existing": ["説明が長い。"]}, [
        one, {**one, "sentence": " 説明した。 "}, said("説明", "せつめい", "が長い。", "がながい。"),
        said("説明", "せつめい", "を聞く。", "をきく。", "설명을 듣く다."),
    ])
    assert [answer["sentence"] for answer, *_ in accepted] == ["説明した。"]
    assert reasons == ["이미 있는 예문과 같은 문장이다", "이미 있는 예문과 같은 문장이다", "한국어 뜻에 가나가 있다"]


def test_result_rewrites_the_agents_example_but_not_mine(session, client):
    kanan = word_with_glosses(session, "감안", surface="勘案", reading="かんあん", agent_done=True)
    edited = word_with_glosses(session, "설명", surface="説明", reading="せつめい", agent_done=True)
    mine = word_with_glosses(session, "내일", surface="明日", reading="あした", agent_done=True)
    session.add_all([
        Example(word=kanan, sentence="옛 문장", reading="옛", korean="옛 뜻", form="勘案", written_by="에이전트", unsure=True),
        Example(word=edited, sentence="고친 문장", reading="-", korean="-", form="説明", written_by="에이전트", edited=True),
        Example(word=mine, sentence="내가 쓴 문장", reading="-", korean="-", form="明日", written_by="나"),
    ])
    task = example_task(session, kanan, edited, mine)
    explained = {"sentence": "先生が説明した。", "reading": "せんせいがせつめいした。", "korean": "선생님이 설명했다.", "form": "説明", "unsure": False}
    tomorrow = {"sentence": "明日は休みだ。", "reading": "あしたはやすみだ。", "korean": "내일은 쉬는 날이다.", "form": "明日", "unsure": False}
    assert send(client, task, KANAN, explained, tomorrow).status_code == 200
    # 에이전트의 낡은 예문은 바뀌고, 내가 쓰거나 고친 예문은 그대로 수에 들어 그 곁에 더해진다.
    assert sentences(session) == {
        "勘案": [KANAN["sentence"]], "説明": ["고친 문장", "先生が説明した。"], "明日": ["내가 쓴 문장", "明日は休みだ。"],
    }
    assert examples(session)["勘案"] == (KANAN["sentence"], KANAN["reading"], KANAN["korean"], "勘案", "에이전트", False)
    assert session.scalar(select(Example).where(Example.word_id == kanan.id)).source_hash == word_hash("勘案", "かんあん", ["감안"])


def test_result_skips_words_that_changed_or_went_away(session, client):
    kanan = word_with_glosses(session, "감안", surface="勘案", reading="かんあん", agent_done=True)
    changed = word_with_glosses(session, "설명", surface="説明", reading="せつめい", agent_done=True)
    gone = word_with_glosses(session, "내일", surface="明日", reading="あした", agent_done=True)
    task = example_task(session, kanan, changed, gone)
    assert claim(client, kinds=["example"])["task"]["id"] == task.id
    # 받아 간 사이에 뜻이 바뀌고, 단어가 지워졌다.
    session.add(WordGloss(word=changed, position=2, gloss="해설", written_by="옮겨 적음"))
    session.delete(gone)
    session.commit()
    explained = {"sentence": "先生が説明した。", "reading": "せんせいがせつめいした。", "korean": "뜻", "form": "説明", "unsure": False}
    tomorrow = {"sentence": "明日は休みだ。", "reading": "あしたはやすみだ。", "korean": "뜻", "form": "明日", "unsure": False}
    output = {"examples": [{"ref": ref, **answer} for ref, answer in enumerate((KANAN, explained, tomorrow), 1)]}
    assert client.post(f"/api/agent/tasks/{task.id}/result", json={"output": output, "tokens": 10}).json() == {"status": "끝남"}
    assert list(examples(session)) == ["勘案"]
    # 뜻이 바뀐 단어는 예문이 없는 채로 남아 다음에 다시 올라간다. 勘案는 모자란 둘을 다시 묻는다.
    assert [(word_id, row["count"]) for word_id, row in waiting_words(session)] == [(kanan.id, 2), (changed.id, 3)]


def test_queue_hands_out_the_rows_as_they_are_now(session, client):
    kanan = word_with_glosses(session, "감안", surface="勘案", reading="かんあん", agent_done=True)
    gone = word_with_glosses(session, "내일", surface="明日", reading="あした", agent_done=True)
    task = example_task(session, kanan, gone)
    # 올린 뒤에 뜻 맞추기나 고침으로 값이 달라졌다. 지워진 단어의 줄은 그대로 둔다.
    kanan.reading, kanan.pos = "かんがん", "명사"
    session.add(WordGloss(word=kanan, position=2, gloss="고려", written_by="옮겨 적음"))
    session.delete(gone)
    session.commit()
    give(session, kanan, "勘案した。")
    session.execute(update(Example).values(source_hash="옛 값"))
    session.commit()
    assert claim(client, kinds=["example"])["task"]["input"] == {"words": [
        # 그 예문은 옛 값으로 쓴 것이어서 수에 들지 않는다.
        {"ref": 1, "surface": "勘案", "reading": "かんがん", "glosses": ["감안", "고려"], "pos": "명사", "count": 3, "existing": []},
        {"ref": 2, "surface": "明日", "reading": "あした", "glosses": ["내일"], "pos": "", "count": 3, "existing": []},
    ]}


def test_task_queued_before_29_goes_out_in_the_new_shape(session, client):
    kanan = word_with_glosses(session, "감안", surface="勘案", reading="かんあん", pos="명사", agent_done=True)
    give(session, kanan, "勘案した。")
    # 29 전에 올린 작업의 줄에는 count와 existing이 없다. 내줄 때 지금의 모양으로 맞춘다.
    old_row = {"ref": 1, **row("勘案", "かんあん", "감안")}
    task = add_task(session, "example", target={"word": [kanan.id]}, payload={"words": [old_row]})
    sent = claim(client, kinds=["example"])["task"]
    assert sent["id"] == task.id and sent["input"]["words"] == [{**old_row, "count": 2, "existing": ["勘案した。"]}]
    # 옛 작업을 받아 간 작업꾼이 예문 하나로 답해도 모양이 맞는다(줄에 count가 없으면 하나로 본다).
    old = add_task(session, "example", target={"word": [kanan.id]}, payload={"words": [old_row]})
    agent_example.check(old, {"examples": [{"ref": 1, **KANAN}]})
    with pytest.raises(OutputError, match="count보다 많다"):
        agent_example.check(old, {"examples": [{"ref": 1, **KANAN}, {"ref": 1, **KANAN}]})


# "처리 중"과 따로

def test_example_never_makes_a_word_processing(session, client):
    kanan = word_with_glosses(session, "감안", surface="勘案", reading="かんあん", agent_done=True, pos="명사")
    assert enqueue_examples(session, [kanan]) == 1
    session.commit()
    task, = example_tasks(session)
    assert task.target == {"word": [kanan.id]} and (task.origin, task.run_id, task.intake_id) == ("넣기", None, None)
    # 예문이 대기 중이어도 단어는 처리가 끝난 것이다. 화면에 처리 중으로 보이지 않고 퀴즈와 주사위에 나온다.
    assert kanan.agent_done
    detail = client.get(f"/api/words/{kanan.id}").json()
    assert detail["processing"] is None and detail["examples"] == []
    assert client.get("/api/random", params={"kind": "word"}).json()["id"] == kanan.id

    # 다른 작업이 끝나면 예문이 대기 중이어도 `agent_done`이 켜진다.
    kanan.agent_done = False
    merge = add_task(session, "merge_glosses", target={"word": [kanan.id]}, payload={
        "word": {"surface": "勘案", "reading": "かんあん"}, "sources": [{"card": "勘", "glosses": ["감안"]}],
    })
    assert claim(client)["task"]["id"] == merge.id
    done = client.post(f"/api/agent/tasks/{merge.id}/result", json={
        "output": {"result": "merged", "glosses": ["감안"], "note": ""}, "tokens": 5,
    })
    assert done.status_code == 200
    session.expire_all()
    assert kanan.agent_done and task.status == "대기"


def test_example_result_does_not_finish_a_word_that_is_still_processing(session, client, clock):
    kanan = word_with_glosses(session, "감안", surface="勘案", reading="かんあん", agent_done=False)
    merge = add_task(session, "merge_glosses", target={"word": [kanan.id]}, status="진행 중", claimed_at=clock.now)
    task = example_task(session, kanan)
    assert send(client, task, KANAN).json() == {"status": "끝남"}
    session.expire_all()
    # 다른 작업이 남은 단어다. 예문이 끝났다고 처리가 끝난 것이 아니다.
    assert not kanan.agent_done and merge.status == "진행 중" and list(examples(session)) == ["勘案"]

    # 남은 작업이 없는데 꺼져 있던 단어도 예문이 켜지 않는다. 켜고 끄는 것은 다른 종류의 일이다.
    other = word_with_glosses(session, "설명", surface="説明", reading="せつめい", agent_done=False)
    explained = {"sentence": "先生が説明した。", "reading": "せんせいがせつめいした。", "korean": "뜻", "form": "説明", "unsure": False}
    assert send(client, example_task(session, other), explained).status_code == 200
    session.expire_all()
    assert not other.agent_done
    # 세 번 틀려 실패로 굳어도 같다.
    third = word_with_glosses(session, "내일", surface="明日", reading="あした", agent_done=False)
    failing = example_task(session, third)
    for _ in range(3):
        assert claim(client, kinds=["example"])["task"]["id"] == failing.id
        assert client.post(f"/api/agent/tasks/{failing.id}/result", json={"output": {"examples": []}, "tokens": 1}).status_code == 400
    session.expire_all()
    assert failing.status == "실패" and not third.agent_done


def test_quiz_takes_words_whose_example_is_waiting(session, client):
    from yomori.models import Kanji, WordKanji

    char = Kanji(char="勘", status="등록", meaning="헤아릴 감")
    session.add(char)
    words = [
        word_with_glosses(session, gloss, surface=surface, reading=reading, agent_done=True)
        for surface, reading, gloss in (("勘案", "かんあん", "감안"), ("勘定", "かんじょう", "계산"), ("勘弁", "かんべん", "용서"), ("勘違い", "かんちがい", "착각"))
    ]
    session.add_all(WordKanji(word=word, kanji=char, position=1) for word in words)
    session.commit()
    assert enqueue_examples(session, words) == 1
    session.commit()
    quiz = client.post("/api/quiz", json={"type": "meaning"})
    assert quiz.status_code == 200, quiz.text
    assert {question["word_id"] for question in quiz.json()["questions"]} == {word.id for word in words}


# 큐의 순서

def test_examples_come_after_everything_else(session, client, clock):
    word = word_with_glosses(session, "감안", surface="勘案", reading="かんあん", agent_done=True)
    old = clock.now - timedelta(days=1)
    from_notes = example_task(session, word, created_at=old)
    from_screen = example_task(session, word, created_at=old + timedelta(hours=1), origin="화면 입력")
    notes_task = add_task(session, "merge_glosses", created_at=clock.now)
    intake = Intake(surface="勘案", status="진행 중", in_dict=True)
    session.add(intake)
    screen_task = add_task(session, "merge_glosses", created_at=clock.now + timedelta(seconds=1), origin="화면 입력", intake=intake)
    # 화면 입력, 넣기의 다른 종류, 그다음이 예문이다. 예문끼리는 화면에서 넣은 단어의 것이 먼저다.
    assert [claim(client)["task"]["id"] for _ in range(4)] == [screen_task.id, notes_task.id, from_screen.id, from_notes.id]
    assert claim(client)["reason"] == "empty"


# 넣기가 올리기

CARD = "## 明 밝을 명\n0001\n### 음독\n説明 せつめい 설명\n### 특\n明日 あした 내일\n### 음\nめい\n"


def answer_all(client, session):
    """대기 중인 예문 작업을 모두 받아, 줄마다 그 단어가 든 서로 다른 문장을 count개 답한다."""
    while (task := claim(client, kinds=["example"])["task"]) is not None:
        output = {"examples": [{
            "ref": item["ref"], "sentence": f"{item['surface']}{end}", "reading": f"{item['reading']}{end}",
            "korean": f"{item['glosses'][0]}이다.", "form": item["surface"], "unsure": False,
        } for item in task["input"]["words"] for end in ["だ。", "です。", "だった。"][:item["count"]]]}
        assert client.post(f"/api/agent/tasks/{task['id']}/result", json={"output": output, "tokens": 50}).status_code == 200
    session.expire_all()


def test_import_queues_examples_once_and_again_only_when_the_word_changes(session, notes, client, monkeypatch):
    monkeypatch.setattr(importer_example, "EXAMPLE_BATCH", 2)
    write(notes, "0001.md", CARD)
    write(notes, "어휘/시간.md", "とっくに 벌써\n")
    first = run_import(session, get_settings())
    assert first.report["tasks"]["example"] == 2
    tasks = example_tasks(session)
    assert [[item["surface"] for item in task.input["words"]] for task in tasks] == [["説明", "明日"], ["とっくに"]]
    assert all((task.origin, task.run_id) == ("넣기", first.id) for task in tasks)
    assert [task.target["word"] for task in tasks] == [[1, 2], [3]]

    # 같은 폴더로 다시 넣으면 새로 생기지 않는다. 대기 중일 때도, 다 쓴 뒤에도 그렇다.
    assert run_import(session, get_settings()).report["tasks"]["example"] == 0
    answer_all(client, session)
    assert [len(found) for found in sentences(session).values()] == [3, 3, 3] and example_tasks(session) == []
    again = run_import(session, get_settings())
    assert again.report["tasks"]["example"] == 0 and example_tasks(session) == []

    # 뜻이 바뀐 단어만 다시 올라간다. 답이 오면 예문을 새로 쓴다.
    changed = CARD.replace("説明 せつめい 설명", "説明 せつめい 해설")
    write(notes, "0001.md", changed)
    assert run_import(session, get_settings()).report["tasks"]["example"] == 1
    task, = example_tasks(session)
    assert task.input == {"words": [
        {"ref": 1, "surface": "説明", "reading": "せつめい", "glosses": ["해설"], "pos": "", "count": 3, "existing": []},
    ]}
    explained = list(session.scalars(select(Example.id).join(Word).where(Word.surface == "説明").order_by(Example.id)))
    assert examples(session)["説明"][2] == "설명이다."
    answer_all(client, session)
    # 셋이 모두 새 뜻으로 바뀌었다. 낡은 예문의 자리에 들어가서 줄이 늘지 않는다.
    assert examples(session)["説明"][2] == "해설이다."
    assert list(session.scalars(select(Example.id).join(Word).where(Word.surface == "説明").order_by(Example.id))) == explained

    # 내가 고친 예문은 뜻이 바뀌어도 덮지 않고 수에 든다. 나머지 둘만 다시 쓴다.
    mine = session.scalars(select(Example).join(Word).where(Word.surface == "明日").order_by(Example.id)).first()
    mine.sentence, mine.edited = "明日は晴れるでしょう。", True
    session.commit()
    write(notes, "0001.md", changed.replace("明日 あした 내일", "明日 あした 다음 날"))
    assert run_import(session, get_settings()).report["tasks"]["example"] == 1
    task, = example_tasks(session)
    assert [(item["count"], item["existing"]) for item in task.input["words"]] == [(2, ["明日は晴れるでしょう。"])]
    answer_all(client, session)
    assert sentences(session)["明日"] == ["明日は晴れるでしょう。", "明日だ。", "明日です。"]
    assert examples(session)["明日"][2] == "다음 날이다."

    # 예문을 지우면 다시 올라간다. 잘 들어간 예문은 물은 횟수로 세지 않아서 몇 번이고 그렇다.
    for _ in range(4):
        session.delete(session.scalars(select(Example).join(Word).where(Word.surface == "とっくに")).first())
        session.commit()
        assert run_import(session, get_settings()).report["tasks"]["example"] == 1
        answer_all(client, session)


def test_import_leaves_out_words_that_cannot_have_an_example_yet(session, notes, client):
    write(notes, "0001.md", CARD)
    no_gloss = Word(surface="辻褄", reading="つじつま", source="화면 입력", agent_done=False)
    stepping = word_with_glosses(session, "감안", surface="勘案", reading="かんあん")
    done = word_with_glosses(session, "벌써", surface="とっくに", reading="とっくに", agent_done=True)
    from_memo = word_with_glosses(session, "내일", surface="明日", reading="あす", agent_done=True)
    session.add_all([
        no_gloss, Intake(surface="辻褄", status="진행 중", in_dict=True, step="뜻 쓰기", word=no_gloss),
        Intake(surface="勘案", status="불가", in_dict=True, step="카테고리", word=stepping),
        Intake(surface="とっくに", status="끝남", in_dict=True, step="관련 단어", word=done),
    ])
    stepping.source, done.source, from_memo.source = "화면 입력", "화면 입력", "메모"
    session.commit()
    run = run_import(session, get_settings())
    # 노트에 없는 단어(화면에서 넣어 단계가 끝난 단어, 메모에서 옮긴 단어)도 여기서 올라간다.
    # 뜻이 없는 단어와 단계를 지나는 중인 단어는 올리지 않는다.
    task, = example_tasks(session)
    assert [item["surface"] for item in task.input["words"]] == ["とっくに", "明日", "説明", "明日"]
    assert run.report["tasks"]["example"] == 1
    # 예문 작업은 넣기가 올린 단어의 `agent_done`을 건드리지 않는다. 노트에 없는 단어는 그대로 켜져 있다.
    assert done.agent_done and from_memo.agent_done


def test_failed_example_is_not_asked_again_until_the_word_changes(session, notes, client):
    write(notes, "0001.md", CARD)
    run_import(session, get_settings())
    task, = example_tasks(session)
    for _ in range(3):
        assert claim(client, kinds=["example"])["task"]["id"] == task.id
        assert client.post(f"/api/agent/tasks/{task.id}/result", json={"output": {"examples": []}, "tokens": 30}).status_code == 400
    session.expire_all()
    assert task.status == "실패"
    assert run_import(session, get_settings()).report["tasks"]["example"] == 0
    write(notes, "0001.md", CARD.replace("説明 せつめい 설명", "説明 せつめい 해설"))
    assert run_import(session, get_settings()).report["tasks"]["example"] == 1
    retry, = example_tasks(session)
    assert [item["surface"] for item in retry.input["words"]] == ["説明"]


# 실행 기록

def test_examples_do_not_hold_the_run_open(session, notes, client):
    write(notes, "0001.md", CARD)
    run = run_import(session, get_settings())
    assert run.finished_at is None and run.report["tasks"]["example"] == 1
    # 다른 종류의 작업이 다 끝나면 예문이 남아 있어도 실행 기록이 닫히고 단어의 처리가 끝난다.
    for task in session.scalars(select(Task).where(Task.kind != "example", Task.status == "대기")):
        session.delete(task)
    check = add_task(session, "check_words", run=run, target={"word": [1, 2]}, payload={"kanji": None, "words": [
        {"ref": 1, "surface": "説明", "reading": "せつめい", "glosses": ["설명"], "in_dict": True, "dict_en": []},
        {"ref": 2, "surface": "明日", "reading": "あした", "glosses": ["내일"], "in_dict": True, "dict_en": []},
    ]})
    assert claim(client)["task"]["id"] == check.id
    assert client.post(f"/api/agent/tasks/{check.id}/result", json={"output": {"suspects": []}, "tokens": 40}).status_code == 200
    session.expire_all()
    assert run.finished_at is not None and len(example_tasks(session)) == 1
    assert all(word.agent_done for word in session.scalars(select(Word)))
    # 닫힌 뒤에 돈 예문의 토큰도 그 넣기의 것으로 센다.
    answer_all(client, session)
    assert run.tokens == 40 + 50 and [len(found) for found in sentences(session).values()] == [3, 3]

    # 예문만 올린 넣기는 그 자리에서 끝난 것이다.
    session.delete(session.scalars(select(Example)).first())
    session.commit()
    only_examples = run_import(session, get_settings())
    assert only_examples.report["tasks"]["example"] == 1 and only_examples.finished_at is not None
    assert client.get("/api/imports/latest").json()["queued_tasks"] == 1


# 지시문과 어림

def test_prompt_and_estimate(session):
    assert reasoning("example") == "medium"
    prompt = build_prompt("example", {"words": [{"ref": 1, **row("勘案", "かんあん", "감안")}]})
    assert "단어마다 그 단어가 쓰인 예문을 count개 쓴다." in prompt and '"surface":"勘案"' in prompt
    # 실제 단어장의 단어 2,981개. 예문이 없으면 셋씩, 하나씩 있으면 둘씩 쓴다.
    assert estimate_tokens(100, 2981, 2981 * 3) == 1_542_970
    assert estimate_tokens(100, 2981, 2981 * 2) == 1_215_060
    assert row_hash(row("勘案", "かんあん", "감안", pos="명사")) == row_hash(row("勘案", "かんあん", "감안", pos=""))
    assert row_hash(row("勘案", "かんあん", "감안")) != row_hash(row("勘案", "かんあん", "감안", "고려"))
    assert "example" in agent_example.HANDLERS


def test_hermes_failures_count_once_and_shape_failures_count_all(session, client):
    kanan = word_with_glosses(session, "감안", surface="勘案", reading="かんあん", agent_done=True)
    # Hermes가 안 돼 실패로 굳은 작업은 한 번으로 센다. 넣을 때마다 두 번 더 묻는다.
    for _ in range(2):
        assert enqueue_examples(session, [kanan]) == 1
        session.commit()
        task, = example_tasks(session)
        for _ in range(3):
            assert claim(client, kinds=["example"])["task"]["id"] == task.id
            client.post(f"/api/agent/tasks/{task.id}/fail", json={"reason": "Hermes가 1로 끝났다", "tokens": 0, "retry": True})
        assert example_tasks(session) == []
    assert [word_id for word_id, _ in waiting_words(session)] == [kanan.id]
    # 답의 모양이 세 번 틀려 굳은 작업은 다 물은 것으로 센다.
    other = word_with_glosses(session, "설명", surface="説明", reading="せつめい", agent_done=True)
    assert enqueue_examples(session, [other]) == 1
    session.commit()
    task, = example_tasks(session)
    for _ in range(3):
        assert claim(client, kinds=["example"])["task"]["id"] == task.id
        client.post(f"/api/agent/tasks/{task.id}/result", json={"output": {"examples": []}, "tokens": 1})
    session.expire_all()
    assert task.status == "실패" and waiting_words(session, [other]) == []


def test_web_checked_word_goes_without_its_part_of_speech(session, client):
    # 웹에서 확인한 단어의 품사는 에이전트가 쓴 글이다. 싣지 않는다. 그래서 사전에 없는 단어로 다룬다.
    word = word_with_glosses(session, "구글로 검색하다", surface="ググる", reading="ググる", pos="동사", agent_done=True)
    session.add(Intake(surface="ググる", status="끝남", in_dict=False, step="관련 단어", word=word))
    session.commit()
    (_, row), = waiting_words(session)
    assert row["pos"] == ""
    example_task(session, word)
    assert claim(client, kinds=["example"])["task"]["input"]["words"][0]["pos"] == ""


def test_merging_two_words_keeps_up_to_three_examples(session):
    from yomori.notefix import merge_words

    def merge(n, keep_by, gone_by):
        keep = word_with_glosses(session, "남는", surface="開く", reading=f"あく{n}")
        gone = word_with_glosses(session, "지워지는", surface="開く", reading=f"ひらく{n}")
        for word, writers, label in ((keep, keep_by, "남는"), (gone, gone_by, "지워지는")):
            for index, by in enumerate(writers, 1):
                session.add(Example(word=word, sentence=f"{label} {index} {by}", reading="-", korean="-", form="開",
                                    written_by="나" if by == "나" else "에이전트", edited=by == "고침"))
        session.commit()
        merge_words(session, gone, keep)
        session.commit()
        return list(session.scalars(select(Example.sentence).where(Example.word_id == keep.id).order_by(Example.id)))

    # 남는 단어에 예문이 없으면 옮긴다. 셋이 찰 때까지 남는 쪽의 것, 지워지는 쪽의 것의 차례로 둔다.
    assert merge(1, [], ["에이전트"]) == ["지워지는 1 에이전트"]
    assert merge(2, ["에이전트"], ["에이전트"]) == ["남는 1 에이전트", "지워지는 1 에이전트"]
    assert merge(3, ["에이전트", "에이전트"], ["에이전트", "에이전트"]) == ["남는 1 에이전트", "남는 2 에이전트", "지워지는 1 에이전트"]
    # 내가 쓰거나 고친 것은 모두 옮기고, 에이전트의 것은 남는 자리만큼만 둔다.
    assert merge(4, ["에이전트", "에이전트", "에이전트"], ["나"]) == ["남는 1 에이전트", "남는 2 에이전트", "지워지는 1 나"]
    assert merge(5, ["나", "나"], ["고침", "에이전트"]) == ["남는 1 나", "남는 2 나", "지워지는 1 고침"]
    assert session.scalar(select(func.count()).select_from(Example)) == 1 + 2 + 3 + 3 + 3


def test_example_result_leaves_the_intake_row_alone(session, client):
    # 예문 작업은 단계가 아니다. 결과가 와도 화면 입력의 줄을 보지 않고 단어를 붙잡지 않는다.
    word = word_with_glosses(session, "감안", surface="勘案", reading="かんあん", agent_done=True)
    session.add(Intake(surface="勘案", status="불가", in_dict=True, step="카테고리", reason="멈춤", word=word))
    session.commit()
    task = example_task(session, word, origin="화면 입력")
    assert send(client, task, KANAN).json() == {"status": "끝남"}
    session.expire_all()
    intake = session.scalars(select(Intake)).one()
    assert word.agent_done and (intake.status, intake.step, intake.reason) == ("불가", "카테고리", "멈춤")


def test_pending_example_goes_out_with_the_new_values_after_a_changed_import(session, notes, client):
    write(notes, "0001.md", CARD)
    run_import(session, get_settings())
    task, = example_tasks(session)
    # 대기 중에 노트의 뜻이 바뀌었다. 묶음은 지우지 않고, 내줄 때 새 값으로 나간다.
    write(notes, "0001.md", CARD.replace("説明 せつめい 설명", "説明 せつめい 해설"))
    assert run_import(session, get_settings()).report["tasks"]["example"] == 0
    assert [row.id for row in example_tasks(session)] == [task.id]
    for other in session.scalars(select(Task).where(Task.kind != "example", Task.status == "대기")):
        session.delete(other)
    session.commit()
    sent = claim(client, kinds=["example"])["task"]
    assert sent["id"] == task.id and sent["input"]["words"][0]["glosses"] == ["해설"]


def test_stale_examples_are_replaced_without_doubling_and_cleared_when_full(session, client):
    kanan = word_with_glosses(session, "감안", surface="勘案", reading="かんあん", pos="명사", agent_done=True)
    stale = give(session, kanan, "勘案した。", "勘案する。", "勘案の上で。")
    session.add(Example(word=kanan, sentence="勘案が要る。", reading="-", korean="-", form="勘案", written_by="나"))
    for row in stale:
        row.source_hash = "옛 값"
    session.commit()
    task = example_task(session, kanan)
    assert [(item["count"], item["existing"]) for item in task.input["words"]] == [(2, ["勘案が要る。"])]
    # 낡은 예문과 문장이 같은 답은 그 줄을 바꾼다. 다른 줄을 바꾸면 같은 문장이 둘 남는다.
    answers = [said("勘案", "かんあん", "する。", "する。"), said("勘案", "かんあん", "すべきだ。", "すべきだ。")]
    assert send_refs(client, task, *((1, answer) for answer in answers)).json() == {"status": "끝남"}
    # 셋이 찼다. 남은 낡은 예문(勘案の上で。)은 지운다. 다 찬 단어는 다시 올라가지 않아 옛 뜻의 문장이 남기 때문이다.
    assert sentences(session) == {"勘案": ["勘案すべきだ。", "勘案する。", "勘案が要る。"]}
    assert waiting_words(session) == []

    # 셋이 차지 않으면 남은 낡은 예문은 그대로 보이다가 다음에 바뀐다.
    other = word_with_glosses(session, "설명", surface="説明", reading="せつめい", pos="명사", agent_done=True)
    for row in give(session, other, "説明した。", "説明する。"):
        row.source_hash = "옛 값"
    session.commit()
    task = example_task(session, other)
    assert send_refs(client, task, (1, said("説明", "せつめい", "が長い。", "がながい。"))).json() == {"status": "끝남"}
    assert sentences(session)["説明"] == ["説明が長い。", "説明する。"]
    assert [(row["count"], row["existing"]) for _, row in waiting_words(session)] == [(2, ["説明が長い。"])]

"""문형의 예문 `grammar_example`과 다시 보기 `check_grammar_example` (40)."""
import pytest
from sqlalchemy import select

from yomori.agent import queue
from yomori.agent.grammar_example import judge, judge_example, normalize_piece
from yomori.agent.kinds import HANDLERS, OutputError
from yomori.config import get_settings
from yomori.db import utc_now
from yomori.importer.example import SHAPE_FAILURE
from yomori.importer.grammar_example import (
    CHECK_KIND, KIND, MAX_ASKS, enqueue_grammar_examples, fixed_parts, fixed_variants,
)
from yomori.importer.run import run_import
from yomori.models import Fix, GrammarExample, Task

from test_grammar_detail import FILE, NOTE, dictionary, finish, items, kanji, tasks  # noqa: F401
from test_grammar_detail import answer as detail_answer
from test_import_run import notes, write  # noqa: F401


# 코드의 검사

def test_fixed_parts_are_the_longest_pieces_outside_parentheses():
    assert fixed_parts("〜かたわら") == [["かたわら"]]
    assert fixed_parts("〜て（こそ）はじめて") == [["はじめて"]]
    assert fixed_parts("〜（よ）うにも〜（でき）ない") == [["うにも"]]
    assert fixed_parts("ただ〜のみ") == [["ただ", "のみ"]]
    assert fixed_parts("〜とみえる・〜とみえて") == [["とみえる"], ["とみえて"]]


def test_fixed_variants_take_kanji_spellings_and_a_dropped_ending():
    variants = fixed_variants("〜をおいて〜ない", [{"text": "おいて", "spelling": "措いて"}])
    assert variants == ["をおいて", "を措いて"]
    # 끝을 떼는 것은 활용하는 끝(う단, い, だ)이고 두 글자 넘게 남을 때뿐이다. 짧은 문형이 아무 문장이나 받지 않게.
    assert fixed_variants("〜かねる", []) == ["かねる", "かね"]
    assert fixed_variants("〜てしかるべきだ", []) == ["てしかるべきだ", "てしかるべき"]
    assert fixed_variants("〜とは", []) == ["とは"]
    assert fixed_variants("〜べく", []) == ["べく"]
    assert fixed_variants("〜であれ", []) == ["であれ"]


def test_pieces_are_split_over_kanji_runs():
    assert normalize_piece("傍ら", "かたわら") == [["傍", "かたわ"], ["ら", ""]]
    assert normalize_piece("のに、", "") == [["のに、", ""]]
    assert normalize_piece("、", "、") == [["、", ""]]
    # 한자가 없는 가나 조각의 읽기는 보지 않는다.
    assert normalize_piece("は", "わ") == [["は", ""]]
    assert normalize_piece("のかたわら、", "のかたわら") == [["のかたわら、", ""]]
    assert normalize_piece("テレビ", "てれび") == [["テレビ", ""]]
    assert normalize_piece("3人", "さんにん") == [["3人", "さんにん"]]
    # 문장 부호가 붙은 조각은 부호를 떼어 한자 덩어리마다 읽기를 나눈다.
    assert normalize_piece("注目している。", "ちゅうもくしている") == [["注目", "ちゅうもく"], ["している", ""], ["。", ""]]
    assert normalize_piece("「傍ら」", "「かたわら」") == [["「", ""], ["傍", "かたわ"], ["ら", ""], ["」", ""]]
    for text, reading in (("会社", ""), ("会社", "kaisha"), ("食べる", "のむ")):
        with pytest.raises(ValueError):
            normalize_piece(text, reading)


ROW = {"pattern": "〜かたわら", "meaning": "~하는 한편으로", "kanji": [{"text": "かたわら", "spelling": "傍ら"}],
       "count": 2, "existing": []}


def example(sentence, pieces, korean="그는 일하는 한편으로 소설을 쓴다."):
    return {"ref": 1, "sentence": sentence, "pieces": pieces, "korean": korean}


def test_judge_takes_a_good_example():
    sentence, pieces, korean = judge_example(ROW, example(
        "仕事の傍ら、小説を書く。", [["仕事", "しごと"], ["の", ""], ["傍ら", "かたわら"], ["、", ""], ["小説", "しょうせつ"],
                                ["を", ""], ["書く", "かく"], ["。", ""]],
    ), set())
    assert sentence == "仕事の傍ら、小説を書く。"
    assert pieces == [["仕事", "しごと"], ["の", ""], ["傍", "かたわ"], ["ら、", ""], ["小説", "しょうせつ"], ["を", ""],
                      ["書", "か"], ["く。", ""]]
    assert korean == "그는 일하는 한편으로 소설을 쓴다."
    # 한국어 뜻에 따라 붙은 일본어 문장 부호는 한국어의 것으로 바꾼다.
    *_, korean = judge_example(ROW, example(
        "仕事のかたわら。", [["仕事", "しごと"], ["のかたわら。", ""]], "일하는 한편、소설을 쓴다。"), set())
    assert korean == "일하는 한편, 소설을 쓴다."


@pytest.mark.parametrize(("sentence", "pieces", "korean", "reason"), [
    ("仕事のかたわら書く。", [["仕事", "しごと"], ["のかたわら書く。", ""]], "쓴다", "읽기가 없다"),
    ("仕事のかたわら。", [["仕事", "しごと"], ["のかたわら", ""]], "쓴다", "문장과 다르다"),
    ("仕事のついでに。", [["仕事", "しごと"], ["のついでに。", ""]], "쓴다", "문형"),
    ("仕事のかたわら。", [["仕事", "しごと"], ["のかたわら。", ""]], "work", "한글"),
    ("仕事のかたわら。", [["仕事", "しごと"], ["のかたわら。", ""]], "일의 かたわら", "가나"),
    ("仕事の かたわら。", [["仕事", "しごと"], ["の かたわら。", ""]], "쓴다", "띄어"),
])
def test_judge_rejects(sentence, pieces, korean, reason):
    with pytest.raises(ValueError, match=reason):
        judge_example(ROW, example(sentence, pieces, korean), set())


def test_bad_piece_drops_only_that_example():
    # 조각 하나의 모양이 틀려도 그 예문만 넣지 않는다. 작업은 지난다.
    task = Task(kind=KIND, input={"note": "가", "items": [{**ROW, "ref": 1}]})
    good = example("仕事のかたわら。", [["仕事", "しごと"], ["のかたわら。", ""]])
    bad = example("仕事のかたわらだ。", [["仕事", None], ["のかたわらだ。", ""]])
    HANDLERS[KIND].check(task, {"examples": [good, bad]})
    accepted, reasons = judge({**ROW, "existing": []}, [good, bad])
    assert [found[0] for found in accepted] == ["仕事のかたわら。"]
    assert reasons == ["pieces의 조각은 [글자, 읽기]다"]


def test_judge_drops_repeated_sentences():
    good = example("仕事のかたわら。", [["仕事", "しごと"], ["のかたわら。", ""]], "일하는 한편.")
    accepted, reasons = judge({**ROW, "existing": []}, [good, good])
    assert len(accepted) == 1 and reasons == ["이미 있는 예문과 같은 문장이다"]
    accepted, reasons = judge({**ROW, "existing": ["仕事のかたわら。"]}, [good])
    assert accepted == [] and len(reasons) == 1


def test_shape_is_checked():
    check = HANDLERS[KIND].check
    task = Task(kind=KIND, input={"note": "가", "items": [{**ROW, "ref": 1}]})
    good = example("仕事のかたわら。", [["仕事", "しごと"], ["のかたわら。", ""]])
    check(task, {"examples": [good]})
    for bad in (
        {"examples": []},
        {"examples": [good, good, good]},
        {"examples": [{**good, "pieces": "仕事"}]},
        {"examples": [{**good, "ref": 2}]},
        {"examples": [{**good, "extra": 1}]},
    ):
        with pytest.raises(OutputError):
            check(task, bad)
    check_check = HANDLERS[CHECK_KIND].check
    task = Task(kind=CHECK_KIND, input={"note": "가", "examples": [{"ref": 1}, {"ref": 2}]})
    check_check(task, {"examples": [{"ref": 1, "ok": True, "reason": ""}, {"ref": 2, "ok": False, "reason": "틀렸다"}]})
    for bad in (
        {"examples": [{"ref": 1, "ok": True, "reason": ""}]},
        {"examples": [{"ref": 1, "ok": True, "reason": ""}, {"ref": 2, "ok": False, "reason": " "}]},
        {"examples": [{"ref": 1, "ok": "yes", "reason": ""}, {"ref": 2, "ok": True, "reason": ""}]},
    ):
        with pytest.raises(OutputError):
            check_check(task, bad)


# 올리기와 넣기

DETAIL = detail_answer(
    (1, [kanji("かたわら", "傍ら", "傍ら", "かたわら")], []), (2, [], []), (3, [], []),
)


def ready(session, suspects=()):
    """노트를 넣고 검사와 한자 표기를 마친다."""
    write(get_settings().notes_dir, FILE, NOTE)
    run_import(session, get_settings())
    finish(session, "check_grammar", {"suspects": list(suspects)})


def good_answer(task, *skip):
    """작업의 문형마다 문형의 고정 부분을 넣은 예문을 count개 쓴다."""
    found = []
    for row in task.input["items"]:
        if row["ref"] in skip:
            continue
        fixed = fixed_parts(row["pattern"])[0][0]
        for number in range(row["count"]):
            sentence = f"彼は{number}{fixed}。"
            pieces = [[char, READINGS.get(char, "")] for char in sentence]
            found.append({"ref": row["ref"], "sentence": sentence, "pieces": pieces, "korean": f"예문 {number}"})
    return {"examples": found}


READINGS = {"彼": "かれ", "余": "よ", "儀": "ぎ"}


def stored(session):
    session.expire_all()
    return list(session.scalars(select(GrammarExample).order_by(GrammarExample.id)))


def test_examples_follow_the_details_then_are_checked(session, dictionary):
    ready(session)
    # 한자 표기를 받기 전에는 쓰지 않는다.
    assert tasks(session, KIND) == []
    finish(session, "grammar_detail", DETAIL)
    [task] = tasks(session, KIND)
    rows = items(session)
    assert task.input == {"note": "가", "items": [
        {"ref": 1, "pattern": "〜かたわら", "meaning": "~하는 한편으로", "kanji": [{"text": "かたわら", "spelling": "傍ら"}],
         "count": 2, "existing": []},
        {"ref": 2, "pattern": "〜をおいて〜ない", "meaning": "~를 제외하고 ~없다", "kanji": [], "count": 2, "existing": []},
        {"ref": 3, "pattern": "〜を余儀なくされる", "meaning": "어쩔 수 없이 ~하게 되다", "kanji": [], "count": 2,
         "existing": []},
    ]}
    assert task.target == {"grammar_note": [rows[0].note_id], "grammar_item": [row.id for row in rows]}

    finish(session, KIND, good_answer(task))
    examples = stored(session)
    assert [example.sentence for example in examples] == [
        "彼は0かたわら。", "彼は1かたわら。", "彼は0をおいて。", "彼は1をおいて。", "彼は0を余儀なくされる。", "彼は1を余儀なくされる。",
    ]
    assert examples[0].pieces == [["彼", "かれ"], ["は0かたわら。", ""]]
    assert examples[4].pieces == [["彼", "かれ"], ["は0を", ""], ["余", "よ"], ["儀", "ぎ"], ["なくされる。", ""]]
    assert {(example.written_by, example.unsure, example.checked) for example in examples} == {("에이전트", False, False)}

    # 넣은 예문을 다시 본다. 의심한 것에 확인 필요와 까닭을 붙인다. 지우지 않는다.
    [check] = tasks(session, CHECK_KIND)
    assert check.input["examples"][0] == {
        "ref": 1, "pattern": "〜かたわら", "meaning": "~하는 한편으로", "sentence": "彼は0かたわら。",
        "reading": "かれは0かたわら。", "korean": "예문 0",
    }
    finish(session, CHECK_KIND, {"examples": [
        {"ref": ref, "ok": ref != 2, "reason": "" if ref != 2 else "뜻이 다르다"} for ref in range(1, 7)
    ]})
    examples = stored(session)
    assert all(example.checked for example in examples) and len(examples) == 6
    assert [(example.unsure, example.unsure_reason) for example in examples[:2]] == [(False, None), (True, "뜻이 다르다")]

    # 다시 넣어도 다시 쓰거나 다시 보지 않는다.
    run = run_import(session, get_settings())
    assert run.report["tasks"][KIND] == 0 and run.report["tasks"][CHECK_KIND] == 0


def test_open_or_unapplied_fixes_hold_the_examples(session, dictionary):
    ready(session, [{"ref": 1, "field": "meaning", "reason": "뜻이 다르다", "suggestion": "~하는 한편"}])
    finish(session, "grammar_detail", DETAIL)
    # 열린 후보가 있는 노트에는 쓰지 않는다.
    assert tasks(session, KIND) == []
    fix = session.scalars(select(Fix)).one()
    # 승인했지만 노트에 적용하지 않은 고침도 기다린다.
    fix.status, fix.note_status = "고침", "대기"
    session.commit()
    assert enqueue_grammar_examples(session) == 0
    # 동기화가 노트에 적용하지 못한 고침도 다시 해 보므로 기다린다.
    fix.note_status = "적용 못 함"
    session.commit()
    assert enqueue_grammar_examples(session) == 0
    fix.note_status = "적용함"
    session.commit()
    assert enqueue_grammar_examples(session) == 1


def test_failed_rows_are_asked_again_up_to_three_times(session, dictionary):
    ready(session)
    finish(session, "grammar_detail", DETAIL)
    for _ in range(MAX_ASKS):
        [task] = [task for task in tasks(session, KIND) if task.status == "대기"]
        # 첫 문형의 예문은 늘 어긋난다(문형이 없다).
        output = good_answer(task, 1)
        output["examples"] += [
            {"ref": 1, "sentence": f"彼は{number}。", "pieces": [["彼", "かれ"], [f"は{number}。", ""]], "korean": "예문"}
            for number in range(task.input["items"][0]["count"])
        ]
        finish(session, KIND, output)
        run_import(session, get_settings())
    # 세 번 물어 받지 못한 문형은 더 묻지 않는다. 나머지는 예문이 찼다.
    assert all(task.status == "끝남" for task in tasks(session, KIND)) and len(tasks(session, KIND)) == MAX_ASKS
    assert len(stored(session)) == 4


def test_shape_failure_counts_as_every_ask(session, dictionary):
    ready(session)
    finish(session, "grammar_detail", DETAIL)
    [task] = tasks(session, KIND)
    task.status, task.reason = "실패", SHAPE_FAILURE + ": 키가 다르다"
    session.commit()
    run = run_import(session, get_settings())
    assert run.report["tasks"][KIND] == 0


def test_changed_meaning_rewrites_the_examples(session, dictionary):
    ready(session)
    finish(session, "grammar_detail", DETAIL)
    [task] = tasks(session, KIND)
    finish(session, KIND, good_answer(task))
    first = items(session)[0]
    # 노트에서 뜻을 고쳤다. 다시 검사하고, 검사가 끝나면 다시 쓴다.
    write(get_settings().notes_dir, FILE, NOTE.replace("~하는 한편으로", "~하는 한편"))
    run_import(session, get_settings())
    assert [task for task in tasks(session, KIND) if task.status == "대기"] == []
    finish(session, "check_grammar", {"suspects": []})
    again = [task for task in tasks(session, KIND) if task.status == "대기"]
    assert [[row["pattern"] for row in task.input["items"]] for task in again] == [["〜かたわら"]]
    finish(session, KIND, good_answer(again[0]))
    examples = stored(session)
    assert len(examples) == 6
    # 옛 뜻으로 쓴 예문은 지웠다.
    assert len([example for example in examples if example.item_id == first.id]) == 2


def test_my_examples_are_kept_and_counted(session, dictionary):
    ready(session)
    first = items(session)[0]
    session.add(GrammarExample(item_id=first.id, sentence="私のかたわら。", pieces=[["私", "わたし"], ["のかたわら。", ""]],
                               korean="내 곁", written_by="나"))
    session.commit()
    finish(session, "grammar_detail", DETAIL)
    [task] = tasks(session, KIND)
    assert task.input["items"][0]["count"] == 1 and task.input["items"][0]["existing"] == ["私のかたわら。"]


def test_sample_spreads_over_the_note(session, dictionary):
    ready(session)
    finish(session, "grammar_detail", DETAIL)
    for task in tasks(session, KIND):
        session.delete(task)
    session.commit()
    assert enqueue_grammar_examples(session, limit=2) == 1
    session.commit()
    [task] = tasks(session, KIND)
    assert [row["pattern"] for row in task.input["items"]] == ["〜かたわら", "〜をおいて〜ない"]


def test_worker_kinds_are_registered():
    from yomori.agent.prompts import INSTRUCTIONS, reasoning

    assert KIND in INSTRUCTIONS and CHECK_KIND in INSTRUCTIONS
    assert reasoning(KIND) == "medium" and reasoning(CHECK_KIND) == "medium"
    assert queue is not None


def test_deleted_example_is_written_again(session, dictionary):
    ready(session)
    finish(session, "grammar_detail", DETAIL)
    [task] = tasks(session, KIND)
    finish(session, KIND, good_answer(task))
    first = stored(session)[0]
    session.delete(first)
    session.commit()
    run = run_import(session, get_settings())
    assert run.report["tasks"][KIND] == 1
    again = [task for task in tasks(session, KIND) if task.status == "대기"][0]
    assert [(row["pattern"], row["count"], row["existing"]) for row in again.input["items"]] == [
        ("〜かたわら", 1, ["彼は1かたわら。"]),
    ]

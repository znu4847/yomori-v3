"""문형의 한자 표기와 후리가나 `grammar_detail` (39)."""
import pytest
from sqlalchemy import URL, create_engine, insert, select

from yomori.agent import queue
from yomori.agent.kinds import HANDLERS, OutputError
from yomori.config import get_settings
from yomori.db import utc_now
from yomori.importer.grammar_detail import KIND, enqueue_details, judge, pattern_hash, ruby
from yomori.importer.run import run_import
from yomori.jmdict.lookup import open_dictionary
from yomori.jmdict.models import DictForm
from yomori.models import GrammarItem, Task

from test_import_run import notes, write  # noqa: F401

FILE = "언어지식/문법/가.md"
NOTE = "## 동시발생\n〜かたわら ~하는 한편으로\n〜をおいて〜ない ~를 제외하고 ~없다\n〜を余儀なくされる 어쩔 수 없이 ~하게 되다\n"

# (표기, 읽기, 항목, 한자인가, 흔한가, 태그)
FORMS = [
    ("傍ら", "かたわら", "g1", True, True, []), ("かたわら", "かたわら", "g1", False, True, []),
    ("措く", "おく", "g2", True, False, []), ("おく", "おく", "g2", False, False, []),
    ("置く", "おく", "g3", True, True, []), ("おく", "おく", "g3", False, True, []),
    ("言う", "いう", "g4", True, True, []), ("云う", "いう", "g4", True, False, ["rK"]),
    ("いう", "いう", "g4", False, True, []),
    ("嘗て", "かつて", "g5", True, False, []), ("かつて", "かつて", "g5", False, True, []),
    ("余儀ない", "よぎない", "g6", True, True, []), ("よぎない", "よぎない", "g6", False, True, []),
    ("皮切り", "かわきり", "g7", True, True, []), ("かわきり", "かわきり", "g7", False, True, []),
]


def add_forms(path, forms=FORMS):
    engine = create_engine(URL.create("sqlite", database=str(path)))
    with engine.begin() as connection:
        connection.execute(insert(DictForm.__table__), [
            {"surface": surface, "reading": reading, "entry_id": entry, "is_kanji": is_kanji, "common": common, "tags": tags}
            for surface, reading, entry, is_kanji, common, tags in forms
        ])
    engine.dispose()


@pytest.fixture
def dictionary(notes):  # noqa: F811
    path = get_settings().dictionary_path
    add_forms(path)
    with open_dictionary(path) as connection:
        yield connection


def kanji(text, spelling, lemma, lemma_reading):
    return {"text": text, "spelling": spelling, "lemma": lemma, "lemma_reading": lemma_reading}


def furi(text, reading, lemma, lemma_reading):
    return {"text": text, "reading": reading, "lemma": lemma, "lemma_reading": lemma_reading}


def test_ruby_aligns_the_reading_over_kanji_runs():
    assert ruby("傍ら", "かたわら") == [["傍", "かたわ"], ["ら", ""]]
    assert ruby("皮切り", "かわきり") == [["皮切", "かわき"], ["り", ""]]
    assert ruby("余儀なく", "よぎなく") == [["余儀", "よぎ"], ["なく", ""]]
    assert ruby("差し支えない", "さしつかえない") == [["差", "さ"], ["し", ""], ["支", "つか"], ["えない", ""]]
    assert ruby("傍ら", "かたわり") is None
    # 한자가 없으면 달 것이 없다.
    assert ruby("かたわら", "かたわら") is None


def test_judge_keeps_spellings_in_the_dictionary(dictionary):
    forms, furigana, reasons = judge("〜をおいて〜ない", {"kanji": [
        kanji("おいて", "措いて", "措く", "おく"), kanji("おいて", "置いて", "置く", "おく"),
    ], "furigana": []}, dictionary)
    assert reasons == []
    assert forms == [
        {"text": "おいて", "spelling": "措いて", "lemma": "措く", "lemma_reading": "おく",
         "ruby": [["措", "お"], ["いて", ""]], "rare": False},
        {"text": "おいて", "spelling": "置いて", "lemma": "置く", "lemma_reading": "おく",
         "ruby": [["置", "お"], ["いて", ""]], "rare": False},
    ]
    assert furigana == []


def test_judge_marks_rare_spellings(dictionary):
    forms, _, reasons = judge("〜といって", {"kanji": [
        kanji("いって", "云って", "云う", "いう"), kanji("いって", "言って", "言う", "いう"),
    ], "furigana": []}, dictionary)
    assert reasons == [] and [(form["spelling"], form["rare"]) for form in forms] == [("云って", True), ("言って", False)]
    # 가나 표기는 흔한데 한자 표기는 흔하지 않으면 드묾이다.
    forms, _, _ = judge("〜かつて", {"kanji": [kanji("かつて", "嘗て", "嘗て", "かつて")], "furigana": []}, dictionary)
    assert forms[0]["rare"] is True


def test_judge_rejects_what_the_dictionary_does_not_back(dictionary):
    forms, furigana, reasons = judge("〜かたわら", {"kanji": [
        kanji("かたわら", "片割ら", "片割る", "かたわる"),  # 사전에 없다
        kanji("かたはら", "傍ら", "傍ら", "かたわら"),  # 문형에 없다
        kanji("かたわら", "傍り", "傍ら", "かたわら"),  # 사전형과 이어지지 않는다
        kanji("かたわら", "カタワラ", "傍ら", "かたわら"),  # 한자가 없다
        kanji("かたわら", "傍ら", "傍ら", "かたわら"),
        kanji("かたわら", "傍ら", "傍ら", "かたわら"),  # 같은 것이 두 번
    ], "furigana": [furi("かたわら", "かたわら", "傍ら", "かたわら")]}, dictionary)
    assert [form["spelling"] for form in forms] == ["傍ら"]
    assert furigana == []
    assert len(reasons) == 5
    assert "사전에 없다" in reasons[0]


def test_judge_furigana(dictionary):
    _, furigana, reasons = judge("〜を余儀なくされる", {"kanji": [], "furigana": [
        furi("余儀なく", "よぎなく", "余儀ない", "よぎない"), furi("余儀なく", "よけいなく", "余儀ない", "よぎない"),
    ]}, dictionary)
    assert furigana == [{"text": "余儀なく", "reading": "よぎなく", "lemma": "余儀ない", "lemma_reading": "よぎない",
                         "ruby": [["余儀", "よぎ"], ["なく", ""]]}]
    assert len(reasons) == 1


# 올리기와 넣기

def tasks(session, kind=KIND):
    session.expire_all()
    return list(session.scalars(select(Task).where(Task.kind == kind).order_by(Task.id)))


def items(session):
    session.expire_all()
    return list(session.scalars(select(GrammarItem).order_by(GrammarItem.position)))


def finish(session, kind, output):
    task = queue.claim(session, get_settings(), utc_now(), [kind])["task"]
    assert task is not None
    outcome = queue.result(session, task["id"], output, 100, utc_now())
    assert outcome.status == 200, outcome.body
    return session.get(Task, task["id"])


def answer(*rows):
    return {"items": [{"ref": ref, "kanji": kanji_rows, "furigana": furigana_rows} for ref, kanji_rows, furigana_rows in rows]}


def test_details_wait_for_the_check_and_then_are_stored(session, dictionary):
    write(get_settings().notes_dir, FILE, NOTE)
    run = run_import(session, get_settings())
    # 검사가 끝나기 전에는 올리지 않는다.
    assert tasks(session) == [] and run.report["tasks"][KIND] == 0
    finish(session, "check_grammar", {"suspects": []})
    [task] = tasks(session)
    rows = items(session)
    assert task.input == {"note": "가", "items": [
        {"ref": 1, "pattern": "〜かたわら", "meaning": "~하는 한편으로"},
        {"ref": 2, "pattern": "〜をおいて〜ない", "meaning": "~를 제외하고 ~없다"},
        {"ref": 3, "pattern": "〜を余儀なくされる", "meaning": "어쩔 수 없이 ~하게 되다"},
    ]}
    assert task.target == {"grammar_note": [rows[0].note_id], "grammar_item": [row.id for row in rows]}
    assert (task.origin, task.run_id) == ("넣기", run.id)

    finish(session, KIND, answer(
        (1, [kanji("かたわら", "傍ら", "傍ら", "かたわら")], []),
        (2, [kanji("おいて", "措いて", "措く", "おく"), kanji("おいて", "於いて", "於く", "おく")], []),
        (3, [], [furi("余儀なく", "よぎなく", "余儀ない", "よぎない")]),
    ))
    first, second, third = items(session)
    assert [form["spelling"] for form in first.kanji_forms] == ["傍ら"] and first.furigana == []
    # 사전에 없는 것은 넣지 않는다.
    assert [form["spelling"] for form in second.kanji_forms] == ["措いて"]
    assert third.kanji_forms == [] and third.furigana[0]["text"] == "余儀なく"
    assert all(item.detail_hash == pattern_hash(item.pattern) for item in (first, second, third))

    # 다시 넣어도 다시 묻지 않는다.
    again = run_import(session, get_settings())
    assert len(tasks(session)) == 1 and again.report["tasks"][KIND] == 0


def test_items_checked_before_39_get_details_on_the_next_import(session, dictionary):
    write(get_settings().notes_dir, FILE, NOTE)
    run_import(session, get_settings())
    finish(session, "check_grammar", {"suspects": []})
    # 39 전에 검사를 마친 문형처럼 만든다.
    for task in tasks(session):
        session.delete(task)
    session.commit()
    run = run_import(session, get_settings())
    assert run.report["tasks"][KIND] == 1 and len(tasks(session)) == 1


def test_failed_check_holds_the_details_back(session, dictionary):
    write(get_settings().notes_dir, FILE, NOTE)
    run_import(session, get_settings())
    for _ in range(queue.MAX_ATTEMPTS):
        task = queue.claim(session, get_settings(), utc_now(), ["check_grammar"])["task"]
        queue.fail(session, task["id"], "안 됐다", 0, True, utc_now())
    # 검사를 받지 못한 문형에는 한자 표기를 묻지 않는다.
    assert tasks(session) == []


def test_answer_for_a_changed_pattern_is_not_stored(session, dictionary):
    write(get_settings().notes_dir, FILE, NOTE)
    run_import(session, get_settings())
    finish(session, "check_grammar", {"suspects": []})
    task = queue.claim(session, get_settings(), utc_now(), [KIND])["task"]
    first = items(session)[0]
    first.pattern = "〜かたがた"
    session.commit()
    queue.result(session, task["id"], answer(
        (1, [kanji("かたわら", "傍ら", "傍ら", "かたわら")], []), (2, [], []), (3, [], []),
    ), 100, utc_now())
    first = items(session)[0]
    assert first.kanji_forms is None and first.detail_hash is None


def test_dictionary_without_spelling_tags_holds_details_back(session, dictionary):
    # 39 전의 사전(표기의 태그가 없다)으로는 답을 넣을 수 없다. 작업을 올려 Hermes를 헛되이 부르지 않는다.
    engine = create_engine(URL.create("sqlite", database=str(get_settings().dictionary_path)))
    with engine.begin() as connection:
        connection.exec_driver_sql("ALTER TABLE dict_form DROP COLUMN tags")
    engine.dispose()
    write(get_settings().notes_dir, FILE, NOTE)
    run_import(session, get_settings())
    finish(session, "check_grammar", {"suspects": []})
    assert tasks(session) == []
    run = run_import(session, get_settings())
    assert run.report["tasks"][KIND] == 0 and tasks(session) == []


def test_pending_details_are_not_asked_twice(session, dictionary):
    write(get_settings().notes_dir, FILE, NOTE)
    run_import(session, get_settings())
    finish(session, "check_grammar", {"suspects": []})
    assert len(tasks(session)) == 1
    run = run_import(session, get_settings())
    assert run.report["tasks"][KIND] == 0 and len(tasks(session)) == 1


def test_edited_item_is_asked_without_a_check(session, dictionary):
    write(get_settings().notes_dir, FILE, NOTE)
    run_import(session, get_settings())
    finish(session, "check_grammar", {"suspects": []})
    finish(session, KIND, answer((1, [], []), (2, [], []), (3, [], [])))
    # 관리 화면에서 문형을 고쳤다. 내가 고친 문형은 검사하지 않고 한자 표기만 다시 묻는다.
    first = items(session)[0]
    first.pattern, first.edited = "〜かたがた", True
    assert enqueue_details(session) == 1
    session.commit()
    [_, again] = tasks(session)
    assert [row["pattern"] for row in again.input["items"]] == ["〜かたがた"]


def test_details_wait_for_every_check_of_the_note(session, dictionary, monkeypatch):
    from yomori.importer import grammar as grammar_importer

    monkeypatch.setattr(grammar_importer, "CHECK_GRAMMAR_BATCH", 2)
    write(get_settings().notes_dir, FILE, NOTE)
    run_import(session, get_settings())
    assert len(tasks(session, "check_grammar")) == 2
    finish(session, "check_grammar", {"suspects": []})
    # 노트의 검사 작업이 남아 있으면 올리지 않는다.
    assert tasks(session) == []
    finish(session, "check_grammar", {"suspects": []})
    [task] = tasks(session)
    assert len(task.input["items"]) == 3


def test_shape_is_checked():
    task = Task(kind=KIND, input={"note": "가", "items": [
        {"ref": 1, "pattern": "〜かたわら", "meaning": "~하는 한편으로"},
        {"ref": 2, "pattern": "〜まい", "meaning": "~하지 않겠다"},
    ]})
    check = HANDLERS[KIND].check
    check(task, answer((1, [kanji("かたわら", "傍ら", "傍ら", "かたわら")], []), (2, [], [])))
    bad = [
        answer((1, [], [])),  # ref 2가 없다
        answer((1, [], []), (2, [], []), (2, [], [])),  # 두 번
        answer((1, [], []), (3, [], [])),
        answer((1, [{"text": "かたわら", "spelling": "傍ら"}], []), (2, [], [])),
        answer((1, [], [{"text": "余儀なく", "reading": 3, "lemma": "余儀ない", "lemma_reading": "よぎない"}]), (2, [], [])),
        {"items": [{"ref": 1, "kanji": []}, {"ref": 2, "kanji": [], "furigana": []}]},
        {"answers": []},
    ]
    for output in bad:
        with pytest.raises(OutputError):
            check(task, output)

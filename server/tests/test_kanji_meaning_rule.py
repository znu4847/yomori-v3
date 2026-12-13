"""한자 정보: 카드는 더해도 되는 자료다. 명세 "v3 워크플로" 4(2026-12-13).

단어에 나온 한자는 카드가 없어도 단어장의 한자이고, 나중에 온 카드가 지금 뜻을 덮어쓰지 않는다.
"""
import json

import pytest
from sqlalchemy import select

from test_api_browse import client  # noqa: F401
from yomori.agent.kinds import HANDLERS
from yomori.config import get_settings
from yomori.importer.run import run_import
from yomori.jmdict.load import load
from yomori.kanjidic.load import load as load_kanji
from yomori.models import Fix, Kanji, KanjiReading, Task, WordKanji
from yomori.review import confirm

from test_import_run import SAMPLE, write


def entry(char, korean, on, kun):
    readings = [{"type": "korean_h", "onType": None, "status": None, "value": value} for value in korean]
    readings += [{"type": "ja_on", "onType": None, "status": None, "value": value} for value in on]
    readings += [{"type": "ja_kun", "onType": None, "status": None, "value": value} for value in kun]
    return {"literal": char, "readingMeaning": {"groups": [{"readings": readings, "meanings": []}], "nanori": []}}


@pytest.fixture
def notes(tmp_path, monkeypatch):
    folder = tmp_path / "notes"
    folder.mkdir()
    monkeypatch.setenv("YOMORI_NOTES_DIR", str(folder))
    load(SAMPLE)
    dictionary = tmp_path / "kanjidic.json"
    dictionary.write_text(json.dumps({
        "version": "test", "languages": ["en"], "dictDate": "2026-01-01", "fileVersion": 4,
        "databaseVersion": "test", "characters": [
            entry("除", ["제"], ["ジョ", "ジ"], ["のぞ.く"]),
            entry("雪", ["설"], ["セツ"], ["ゆき"]),
        ],
    }, ensure_ascii=False), encoding="utf-8")
    load_kanji(dictionary)
    return folder


CARD = "## 雪 {meaning}\n0001\n### 음독\n除雪 じょせつ 제설\n{extra}### 음\nセツ\n### 훈\n雪 ゆき\n"


def card(notes, meaning="눈 설", extra=""):
    write(notes, "0001.md", CARD.format(meaning=meaning, extra=extra).replace("## 雪 \n", "## 雪\n"))


def snow(session):
    session.expire_all()
    return session.scalar(select(Kanji).where(Kanji.char == "雪"))


def meaning_fixes(session, char="雪"):
    return list(session.scalars(
        select(Fix).join(Kanji, Fix.kanji_id == Kanji.id).where(Kanji.char == char, Fix.field == "뜻").order_by(Fix.id)
    ))


def answer_meanings(session, answers):
    """올라간 kanji_meaning에 에이전트가 답했다."""
    tasks = list(session.scalars(select(Task).where(Task.kind == "kanji_meaning", Task.status == "대기")))
    for task in tasks:
        wanted = [row["char"] for row in task.input["kanji"]]
        HANDLERS["kanji_meaning"].apply(session, task, {"meanings": [
            {"char": char, "meaning": answers[char], "unsure": False} for char in wanted
        ]})
        task.status = "끝남"
    session.commit()
    return tasks


def word_first(session, notes):
    """`除雪`만 넣고 에이전트가 뜻을 채운다. 雪는 카드 없이 단어장의 한자다."""
    write(notes, "어휘/날씨.md", "除雪 じょせつ 제설\n")
    run_import(session, get_settings())
    assert snow(session).status == "임시"
    assert answer_meanings(session, {"除": "덜 제", "雪": "눈 설"})
    kanji = snow(session)
    assert kanji.meaning == "눈 설"
    link = session.scalar(select(WordKanji).where(WordKanji.kanji_id == kanji.id))
    return kanji, link.id


def test_snow_card_after_the_word_keeps_meaning_and_link(session, notes):
    kanji, link_id = word_first(session, notes)
    session.add(KanjiReading(kanji=kanji, kind="음", reading="せつ", written_by="사전"))
    session.commit()

    card(notes)
    second = run_import(session, get_settings())
    kanji = snow(session)
    assert (kanji.status, kanji.book_id, kanji.meaning) == ("등록", "0001", "눈 설")
    assert meaning_fixes(session) == [] and not kanji.needs_review
    # 단어 연결은 그대로이고 카드의 섹션이 읽기 종류를 정한다.
    link = session.scalar(select(WordKanji).where(WordKanji.kanji_id == kanji.id))
    assert (link.id, link.reading_type, link.card_order) == (link_id, "음독", 1)
    # 사전이 채운 읽기는 카드에 없어도 남는다. 카드의 읽기는 더한다.
    assert sorted((row.kind, row.reading, row.written_by) for row in session.scalars(
        select(KanjiReading).where(KanjiReading.kanji_id == kanji.id)
    )) == [("음", "せつ", "사전"), ("음", "セツ", "옮겨 적음"), ("훈", "ゆき", "옮겨 적음")]
    # 카드에서 뜻을 다시 묻지 않는다.
    assert not session.scalars(select(Task).where(Task.kind == "kanji_meaning", Task.run_id == second.id)).all()


def test_snow_card_with_another_meaning_is_a_candidate(session, notes, client):  # noqa: F811
    word_first(session, notes)
    card(notes, "흰 설")
    second = run_import(session, get_settings())
    kanji = snow(session)
    assert (kanji.status, kanji.meaning) == ("등록", "눈 설")
    fix, = meaning_fixes(session)
    assert (fix.current, fix.suggestion, fix.found_by, fix.status) == ("눈 설", "흰 설", "코드", "대기")
    assert fix.reason == "카드의 뜻이 지금 뜻과 다르다: 흰 설. 한자 사전의 한국어 음: 설"
    assert kanji.needs_review and kanji.review_note == "카드의 뜻이 지금 뜻과 다르다: 흰 설"
    assert {"kind": "kanji", "label": "雪", "note": kanji.review_note} in second.report["needs_review"]

    # 확인 목록은 지금 뜻 → 새 뜻과 근거를 보인다.
    item, = [item for item in client.get("/api/fixes").json()["items"] if item["kanji"] == {"char": "雪"}]
    assert (item["field"], item["current"], item["suggestion"], item["fixable"]) == ("뜻", "눈 설", "흰 설", True)
    assert "한자 사전의 한국어 음: 설" in item["reason"]


def test_same_material_again_makes_no_new_candidate(session, notes):
    word_first(session, notes)
    card(notes, "흰 설")
    run_import(session, get_settings())
    # 같은 노트를 다시 넣는다. 바뀐 카드가 없어 건너뛴다.
    again = run_import(session, get_settings())
    assert again.report["counts"]["kanji"]["skipped"] == 1
    # 카드의 다른 곳이 바뀌어 다시 읽어도 같은 (한자, 새 뜻)은 다시 올리지 않는다.
    card(notes, "흰 설", "雪 ゆき 눈\n")
    run_import(session, get_settings())
    fix, = meaning_fixes(session)

    # 내가 "맞음"으로 지금 뜻을 지킨 뒤에도 같은 새 뜻은 다시 올리지 않는다.
    confirm(session, fix)
    session.commit()
    card(notes, "흰 설", "雪だるま ゆきだるま 눈사람\n")
    run_import(session, get_settings())
    assert [(row.suggestion, row.status) for row in meaning_fixes(session)] == [("흰 설", "맞음")]
    assert snow(session).meaning == "눈 설"

    # 다른 새 뜻은 올린다.
    card(notes, "희다 설")
    run_import(session, get_settings())
    assert [(row.suggestion, row.status) for row in meaning_fixes(session)] == [
        ("흰 설", "맞음"), ("희다 설", "대기"),
    ]
    assert snow(session).meaning == "눈 설"

    # 카드가 또 다른 뜻으로 바뀌면 앞의 열린 후보는 근거가 없어 지운다. 내가 닫은 것은 남는다.
    card(notes, "흴 설")
    run_import(session, get_settings())
    assert [(row.suggestion, row.status) for row in meaning_fixes(session)] == [
        ("흰 설", "맞음"), ("흴 설", "대기"),
    ]
    assert snow(session).review_note == "카드의 뜻이 지금 뜻과 다르다: 흴 설"
    # 카드의 뜻이 지금 뜻과 같아지면 열린 후보가 없다.
    card(notes, "눈 설")
    run_import(session, get_settings())
    assert [(row.suggestion, row.status) for row in meaning_fixes(session)] == [("흰 설", "맞음")]
    assert not snow(session).needs_review and snow(session).meaning == "눈 설"


def test_edited_meaning_is_kept_without_candidate(session, notes):
    kanji, _ = word_first(session, notes)
    kanji.meaning, kanji.edited = "내가 쓴 뜻", True
    session.commit()

    card(notes, "흰 설")
    second = run_import(session, get_settings())
    kanji = snow(session)
    assert (kanji.status, kanji.meaning) == ("등록", "내가 쓴 뜻")
    assert meaning_fixes(session) == []
    assert {"kind": "kanji", "label": "雪", "note": "카드: 0001 흰 설"} in second.report["kept_edited"]


def test_empty_meaning_takes_the_card_and_late_answer_does_not_overwrite(session, notes):
    write(notes, "어휘/날씨.md", "除雪 じょせつ 제설\n")
    run_import(session, get_settings())
    claimed, = session.scalars(select(Task).where(Task.kind == "kanji_meaning"))
    claimed.status = "진행 중"
    session.commit()

    # 에이전트가 답하기 전에 카드가 온다. 지금 뜻이 비었으니 카드의 뜻을 쓴다.
    card(notes)
    run_import(session, get_settings())
    assert snow(session).meaning == "눈 설"

    # 늦게 온 답은 저장하기 직전에 지금 값을 다시 보고 빈칸만 채운다.
    HANDLERS["kanji_meaning"].apply(session, claimed, {"meanings": [
        {"char": "除", "meaning": "덜 제", "unsure": False}, {"char": "雪", "meaning": "흰 설", "unsure": True},
    ]})
    session.commit()
    assert snow(session).meaning == "눈 설" and meaning_fixes(session) == []
    assert session.scalar(select(Kanji.meaning).where(Kanji.char == "除")) == "덜 제"


def test_card_without_meaning_keeps_or_asks(session, notes):
    word_first(session, notes)
    # 카드에 뜻이 없으면 지금 뜻을 그대로 쓴다.
    card(notes, "")
    run_import(session, get_settings())
    assert snow(session).meaning == "눈 설" and meaning_fixes(session) == []

    # 뜻이 빈 한자의 카드에도 뜻이 없으면 에이전트가 채운다.
    write(notes, "0002.md", "## 除\n0002\n### 음독\n除雪 じょせつ 제설\n### 음\nジョ\n")
    removed = session.scalar(select(Kanji).where(Kanji.char == "除"))
    removed.meaning = None
    session.commit()
    third = run_import(session, get_settings())
    task, = session.scalars(select(Task).where(Task.kind == "kanji_meaning", Task.run_id == third.id))
    assert task.target == {"kanji": ["除"]} and task.input["kanji"][0]["korean"] == ["제"]
    assert [fix.reason for fix in meaning_fixes(session, "除")] == ["제목에 뜻이 없다"]

    # 묻는 동안 카드가 또 바뀌어도 받아 간 작업이 있으면 다시 올리지 않는다.
    task.status = "진행 중"
    session.commit()
    write(notes, "0002.md", "## 除\n0002\n### 음독\n除雪 じょせつ 제설\n### 음\nジョ・ジ\n")
    fourth = run_import(session, get_settings())
    assert not session.scalars(select(Task).where(Task.kind == "kanji_meaning", Task.run_id == fourth.id)).all()

    # 에이전트가 빈칸을 채우면 제목에 뜻이 없다는 후보도 닫힌다.
    HANDLERS["kanji_meaning"].apply(session, task, {"meanings": [{"char": "除", "meaning": "덜 제", "unsure": False}]})
    session.commit()
    removed = session.scalar(select(Kanji).where(Kanji.char == "除"))
    assert removed.meaning == "덜 제" and meaning_fixes(session, "除") == [] and not removed.needs_review


def test_pending_task_for_a_word_kanji_moves_when_its_card_has_no_meaning(session, notes):
    write(notes, "어휘/날씨.md", "除雪 じょせつ 제설\n")
    run_import(session, get_settings())
    waiting, = session.scalars(select(Task).where(Task.kind == "kanji_meaning"))
    assert waiting.target == {"kanji": ["除", "雪"]}

    card(notes, "")
    second = run_import(session, get_settings())
    session.expire_all()
    assert [task.target for task in session.scalars(
        select(Task).where(Task.kind == "kanji_meaning").order_by(Task.id)
    )] == [{"kanji": ["除"]}, {"kanji": ["雪"]}]
    assert session.scalar(select(Task.run_id).where(Task.kind == "kanji_meaning", Task.id != waiting.id)) == second.id

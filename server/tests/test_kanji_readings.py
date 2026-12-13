"""임시 한자의 음훈 `kanji_readings`(35). 원래 규칙을 znu가 2026-12-05에 임시로 풀었다."""
import sys

import pytest
from sqlalchemy import select

from test_api_browse import client  # noqa: F401
from test_import_run import notes, write  # noqa: F401
from yomori.agent.kinds import HANDLERS, OutputError
from yomori.config import get_settings
from yomori.importer import kanji_readings
from yomori.importer.run import run_import
from yomori.kanjidic.lookup import KanjiEntry
from yomori.models import Kanji, KanjiReading, Task, Word, WordKanji

KIND = "kanji_readings"


def provisional(session, char, meaning="뜻", words=()):
    kanji = Kanji(char=char, status="임시", meaning=meaning)
    session.add(kanji)
    for surface, reading in words:
        word = Word(surface=surface, reading=reading, source="화면 입력", agent_done=True)
        session.add_all([word, WordKanji(word=word, kanji=kanji, position=surface.index(char) + 1)])
    session.flush()
    return kanji


def readings(session, char):
    session.expire_all()
    return sorted(
        (row.kind, row.reading, row.surface, row.written_by, row.edited)
        for row in session.scalars(select(KanjiReading).join(Kanji).where(Kanji.char == char))
    )


def tasks(session, *statuses):
    return list(session.scalars(
        select(Task).where(Task.kind == KIND, Task.status.in_(statuses or ("대기",))).order_by(Task.id)
    ))


def apply(session, task, output):
    HANDLERS[KIND].check(task, output)
    HANDLERS[KIND].apply(session, task, output)
    session.commit()


def pick(char, on=(), kun=()):
    return {"char": char, "on": list(on), "kun": [{"surface": s, "reading": r} for s, r in kun]}


def run_main(monkeypatch, capsys, *args):
    monkeypatch.setattr(sys, "argv", ["kanji_readings", *args])
    kanji_readings.main()
    return capsys.readouterr().out


@pytest.fixture
def off(monkeypatch):
    monkeypatch.setenv("YOMORI_PROVISIONAL_READINGS", "0")


def kanjium_line(char, on, kun, grade="Kyōiku-Jōyō (1st grade of primary school)"):
    fields = [""] * 17
    fields[0], fields[6], fields[7], fields[12] = char, on, kun, grade
    return "\t".join(fields)


@pytest.fixture
def table():
    """상용한자표(Kanjium `kanjidict.txt`)의 몇 줄. 学은 상용한자이고 叩은 아니다."""
    directory = get_settings().dictionary_source_dir
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "kanjium-kanjidict.txt").write_text("\n".join([
        kanjium_line("学", "ガク", "まな（ぶ）"),
        kanjium_line("懐", "カイ", "ふところ、なつ（かしい）、なつ（く）", "Jōyō (3rd grade of junior high school)"),
        kanjium_line("雑", "ザツ、ゾウ", ""),
        kanjium_line("頭", "トウ、ズ、ト*", "あたま、かしら"),
        kanjium_line("稲", "トウ", "いね、いな*"),
        kanjium_line("株", "", "かぶ"),
        kanjium_line("叩", "", "", "Hyōgaiji"),
        kanjium_line("学", "ガク、ゴウ", "", "Jinmeiyō (traditional variant of Jōyō)"),
    ]) + "\n", encoding="utf-8")
    return directory


# 입력

def test_candidates_are_in_card_form():
    entry = KanjiEntry("生", ["セイ", "ショウ", "-ノウ"], ["い.きる", "う.まれる", "うま.れる", "なま", "-び"], ["생"])
    on, kun = kanji_readings.candidates(entry)
    # 음은 히라가나, 連声으로 바뀐 꼴은 빼고, 훈은 카드와 같은 표기와 읽기다.
    # 보내는 가나가 다른 꼴(生まれる, 生れる)은 둘 다 후보다. 고르는 것은 에이전트다.
    assert on == ["せい", "しょう"]
    assert kun == [
        {"surface": "生きる", "reading": "いきる"}, {"surface": "生まれる", "reading": "うまれる"},
        {"surface": "生れる", "reading": "うまれる"}, {"surface": "生", "reading": "なま"}, {"surface": "生", "reading": "び"},
    ]


def test_jouyou_table_is_in_card_form(notes, table):
    found = kanji_readings.jouyou_table()
    # 상용 음독은 히라가나로, 상용 훈독은 카드의 표기와 읽기로. `*`(덜 쓰는 읽기)도 상용 읽기다.
    assert found["学"] == [("음", "がく", ""), ("훈", "まなぶ", "学ぶ")]
    assert found["懐"] == [("음", "かい", ""), ("훈", "ふところ", "懐"), ("훈", "なつかしい", "懐かしい"), ("훈", "なつく", "懐く")]
    assert found["頭"] == [("음", "とう", ""), ("음", "ず", ""), ("음", "と", ""), ("훈", "あたま", "頭"), ("훈", "かしら", "頭")]
    assert found["稲"][-1] == ("훈", "いな", "稲")
    # 상용한자표에 훈이 없는 한자(雑)와 음이 없는 한자(株)
    assert (found["雑"], found["株"]) == ([("음", "ざつ", ""), ("음", "ぞう", "")], [("훈", "かぶ", "株")])
    # 상용한자가 아닌 줄과 뒤에 다시 나온 줄은 보지 않는다.
    assert "叩" not in found


def test_command_measures_by_default_and_fills_with_the_flag(session, notes, table, monkeypatch, capsys):
    provisional(session, "叩", "두드릴 고", [("叩く", "たたく"), ("袋叩き", "ふくろだたき")])
    provisional(session, "学")
    provisional(session, "〆")  # 상용한자가 아니고 한자 사전에 후보도 없다
    provisional(session, "日")
    registered = Kanji(char="案", status="등록", book_id="0001", meaning="책상 안")
    filled = provisional(session, "袋")
    session.add_all([registered, KanjiReading(kanji=filled, kind="음", reading="たい")])
    session.commit()

    out = run_main(monkeypatch, capsys)
    assert "음훈이 빈 임시 한자 4자" in out
    assert "상용한자표로 채울 것 1자(읽기 2줄)" in out
    assert "에이전트에게 물을 것 2자" in out and "작업 1개(묶음 20)" in out and "토큰" in out
    assert tasks(session) == [] and readings(session, "学") == []

    out = run_main(monkeypatch, capsys, "--batch", "1", "--enqueue")
    assert "1자를 채웠다" in out and "작업 2개를 올렸다" in out
    assert readings(session, "学") == [("음", "がく", "", "사전", False), ("훈", "まなぶ", "学ぶ", "사전", False)]
    queued = tasks(session)
    assert [task.target for task in queued] == [{"kanji": ["叩"]}, {"kanji": ["日"]}]
    assert queued[0].input == {"kanji": [{
        "char": "叩", "meaning": "두드릴 고", "on": ["こう"],
        "kun": [{"surface": "叩く", "reading": "たたく"}, {"surface": "叩く", "reading": "はたく"}, {"surface": "叩", "reading": "すぎ"}],
        "words": [{"surface": "叩く", "reading": "たたく"}, {"surface": "袋叩き", "reading": "ふくろだたき"}],
    }]}
    assert (queued[1].input["kanji"][0]["meaning"], queued[0].origin) == ("뜻", "넣기")

    # 이미 물은 한자는 다시 올리지 않는다. 실패한 작업의 한자는 다시 올린다.
    assert "음훈이 빈 임시 한자 1자" in run_main(monkeypatch, capsys, "--enqueue")
    assert len(tasks(session)) == 2
    queued[1].status = "실패"
    session.commit()
    out = run_main(monkeypatch, capsys, "--enqueue")
    assert "에이전트에게 물을 것 1자" in out and "작업 1개를 올렸다" in out
    assert tasks(session)[-1].target == {"kanji": ["日"]}


def test_command_needs_the_table(session, notes, monkeypatch, capsys):
    with pytest.raises(SystemExit):
        run_main(monkeypatch, capsys, "--enqueue")
    assert "상용한자표" in capsys.readouterr().err


def test_command_does_nothing_when_turned_off(session, notes, table, monkeypatch, capsys, off):
    provisional(session, "叩")
    provisional(session, "学")
    session.commit()
    assert "설정이 꺼져 있다" in run_main(monkeypatch, capsys, "--enqueue")
    assert tasks(session) == [] and readings(session, "学") == []


# 모양 검사

@pytest.fixture
def task(session, notes):
    kanji = [provisional(session, "叩", "두드릴 고", [("叩く", "たたく")]), provisional(session, "学", "배울 학")]
    session.commit()
    dictionary = kanji_readings.load_dictionary(["叩", "学"])
    task, = kanji_readings.make_tasks(kanji_readings.readings_rows(session, kanji, dictionary))
    session.add(task)
    session.commit()
    return task


@pytest.mark.parametrize("output, message", [
    ({"readings": [pick("学"), pick("叩")]}, "순서"),
    ({"readings": [pick("叩")]}, "순서"),
    ({"readings": [pick("叩", ["コウ"]), pick("学")]}, "후보에 없다"),
    ({"readings": [pick("叩", ["こう", "こう"]), pick("学")]}, "두 번"),
    ({"readings": [pick("叩", kun=[("叩く", "たたく"), ("叩く", "たたく")]), pick("学")]}, "두 번"),
    ({"readings": [pick("叩", kun=[("叩", "たたく")]), pick("学")]}, "후보에 없다"),
    ({"readings": [pick("叩", ["がく"]), pick("学")]}, "후보에 없다"),
    ({"readings": [{"char": "叩", "on": []}, pick("学")]}, "키"),
    ({"readings": [{**pick("叩"), "kun": "たたく"}, pick("学")]}, "배열"),
    ({"readings": [{**pick("叩"), "kun": [{"reading": "たたく"}]}, pick("学")]}, "키"),
    ({"readings": [pick("叩"), pick("学")], "more": 1}, "키"),
])
def test_wrong_shapes_are_rejected(task, output, message):
    with pytest.raises(OutputError, match=message):
        HANDLERS[KIND].check(task, output)


# 넣기

def test_fills_only_provisional_kanji_and_marks_the_agent(session, task):
    apply(session, task, {"readings": [pick("叩", ["こう"], [("叩く", "たたく")]), pick("学")]})
    assert readings(session, "叩") == [("음", "こう", "", "에이전트", False), ("훈", "たたく", "叩く", "에이전트", False)]
    assert readings(session, "学") == []

    # 같은 한자를 다시 물으면 에이전트의 읽기를 새 답으로 바꾼다.
    apply(session, task, {"readings": [pick("叩", kun=[("叩く", "はたく")]), pick("学")]})
    assert readings(session, "叩") == [("훈", "はたく", "叩く", "에이전트", False)]


def test_leaves_registered_copied_and_edited_readings_alone(session, task):
    knock, learn = (session.scalar(select(Kanji).where(Kanji.char == char)) for char in "叩学")
    # 그 사이에 카드가 들어와 등록이 된 한자
    knock.status, knock.book_id = "등록", "0009"
    session.add(KanjiReading(kanji=knock, kind="음", reading="こう"))
    # 내가 고친 에이전트의 읽기가 있는 임시 한자
    session.add(KanjiReading(kanji=learn, kind="음", reading="がく", written_by="에이전트", edited=True))
    session.commit()
    apply(session, task, {"readings": [pick("叩", kun=[("叩く", "たたく")]), pick("学")]})
    assert readings(session, "叩") == [("음", "こう", "", "옮겨 적음", False)]
    assert readings(session, "学") == [("음", "がく", "", "에이전트", True)]

    # 상용한자표에서 채운 읽기도 에이전트가 바꾸지 않는다.
    session.query(KanjiReading).filter(KanjiReading.kanji_id == learn.id).delete()
    session.add(KanjiReading(kanji=learn, kind="음", reading="がく", written_by="사전"))
    session.commit()
    apply(session, task, {"readings": [pick("叩"), pick("学", kun=[("学ぶ", "まなぶ")])]})
    assert readings(session, "学") == [("음", "がく", "", "사전", False)]

    # 옮겨 적은 읽기가 있는 임시 한자도 건드리지 않는다.
    learn.status = "임시"
    session.query(KanjiReading).filter(KanjiReading.kanji_id == learn.id).delete()
    session.add(KanjiReading(kanji=learn, kind="음", reading="がく"))
    session.commit()
    apply(session, task, {"readings": [pick("叩"), pick("学")]})
    assert readings(session, "学") == [("음", "がく", "", "옮겨 적음", False)]


def test_does_not_apply_when_turned_off(session, task, off):
    apply(session, task, {"readings": [pick("叩", ["こう"]), pick("学")]})
    assert readings(session, "叩") == []


# 카드가 들어오면

def test_card_readings_join_the_agent_ones(session, notes):
    write(notes, "어휘/몸.md", "叩く たたく 두드리다\n")
    run_import(session, get_settings())
    knock = session.scalar(select(Kanji).where(Kanji.char == "叩"))
    assert knock.status == "임시"
    session.add_all([
        KanjiReading(kanji=knock, kind="음", reading="こう", written_by="사전"),
        KanjiReading(kanji=knock, kind="훈", reading="たたく", surface="叩く", written_by="에이전트"),
        KanjiReading(kanji=knock, kind="훈", reading="すぎ", surface="叩", written_by="에이전트"),
        KanjiReading(kanji=knock, kind="훈", reading="はたく", surface="叩く", written_by="에이전트", edited=True),
    ])
    session.commit()

    write(notes, "0001.md", "## 叩 두드릴 고\n0001\n### 훈독\n叩く たたく 두드리다\n### 음\nこう\n### 훈\n叩く たたく\n")
    report = run_import(session, get_settings())
    # 카드에도 있는 것은 카드의 것이 된다. 카드에 없는 에이전트의 것도 지우지 않는다(명세 "v3 워크플로" 4, 2026-12-13).
    # 내가 고친 것은 남겼다고 알린다. 두 번 들지 않는다.
    assert readings(session, "叩") == [
        ("음", "こう", "", "옮겨 적음", False),
        ("훈", "すぎ", "叩", "에이전트", False),
        ("훈", "たたく", "叩く", "옮겨 적음", False),
        ("훈", "はたく", "叩く", "에이전트", True),
    ]
    assert session.scalar(select(Kanji.status).where(Kanji.char == "叩")) == "등록"
    assert report.report["kept_edited"] == [{"kind": "kanji_reading", "label": "叩 훈 叩く はたく", "note": "카드에서 빠진 읽기를 남겼다"}]


# 뜻에 이어서 올리기

def meaning_task(session, *chars):
    task = Task(kind="kanji_meaning", input={"kanji": [{"char": c, "korean": [], "words": []} for c in chars]},
                target={"kanji": list(chars)}, status="진행 중", origin="화면 입력")
    session.add(task)
    session.commit()
    return task


def test_meaning_fills_and_queues_readings_for_new_provisional_kanji(session, notes, table):
    for char in "叩学〆日":
        session.add(Kanji(char=char, status="임시"))
    session.add(Kanji(char="案", status="등록"))
    session.commit()
    task = meaning_task(session, "叩", "学", "〆", "日", "案")
    HANDLERS["kanji_meaning"].apply(session, task, {"meanings": [
        {"char": char, "meaning": "뜻", "unsure": False} for char in ("叩", "学", "〆", "日", "案")
    ]})
    session.commit()
    # 상용한자는 바로 채운다.
    assert readings(session, "学") == [("음", "がく", "", "사전", False), ("훈", "まなぶ", "学ぶ", "사전", False)]
    queued, = tasks(session)
    # 등록 한자와 사전에 후보가 없는 한자는 빠진다. 뜻 작업의 origin을 따르고 화면 입력에 묶지 않는다.
    assert (queued.target, queued.origin, queued.intake_id) == ({"kanji": ["叩", "日"]}, "화면 입력", None)
    assert [row["meaning"] for row in queued.input["kanji"]] == ["뜻", "뜻"]

    # 이미 올린 한자는 다시 올리지 않는다.
    HANDLERS["kanji_meaning"].apply(session, meaning_task(session, "叩"), {"meanings": [
        {"char": "叩", "meaning": "뜻", "unsure": False}]})
    session.commit()
    assert len(tasks(session)) == 1


def test_meaning_without_the_table_asks_the_agent(session, notes):
    session.add(Kanji(char="学", status="임시"))
    session.commit()
    HANDLERS["kanji_meaning"].apply(session, meaning_task(session, "学"), {"meanings": [
        {"char": "学", "meaning": "뜻", "unsure": False}]})
    session.commit()
    assert [task.target for task in tasks(session)] == [{"kanji": ["学"]}]


def test_meaning_does_not_fill_readings_when_turned_off(session, notes, table, off):
    session.add_all([Kanji(char="叩", status="임시"), Kanji(char="学", status="임시")])
    session.commit()
    HANDLERS["kanji_meaning"].apply(session, meaning_task(session, "叩", "学"), {"meanings": [
        {"char": c, "meaning": "뜻", "unsure": False} for c in "叩学"]})
    session.commit()
    assert tasks(session) == [] and readings(session, "学") == []


# 화면

def test_filled_readings_show_in_detail_and_same_on(session, client):
    bright = Kanji(char="明", status="등록", book_id="0001", meaning="밝을 명")
    name = Kanji(char="名", status="임시", meaning="이름 명")
    life = Kanji(char="命", status="임시", meaning="목숨 명")
    session.add_all([
        KanjiReading(kanji=bright, kind="음", reading="めい"),
        KanjiReading(kanji=name, kind="음", reading="めい", written_by="사전"),
        KanjiReading(kanji=name, kind="훈", reading="な", surface="名", written_by="사전"),
        KanjiReading(kanji=life, kind="음", reading="めい", written_by="에이전트"),
    ])
    session.commit()
    detail = client.get("/api/kanji/名").json()
    assert (detail["on"], detail["kun"], detail["readings_filled_by"]) == (["めい"], [{"surface": "名", "reading": "な"}], "사전")
    assert client.get("/api/kanji/命").json()["readings_filled_by"] == "에이전트"
    detail = client.get("/api/kanji/明").json()
    assert detail["readings_filled_by"] is None
    # 채운 음도 음독이 같은 한자로 이어진다.
    assert [[kanji["char"] for kanji in group["kanji"]] for group in detail["same_on"]] == [["名", "命"]]


# 리뷰에서 나온 것

def test_queue_holds_the_kind_while_turned_off(session, task, monkeypatch):
    from yomori.agent import queue
    from yomori.db import utc_now

    # 끈 동안은 내주지 않고 큐에 남긴다. 다시 켜면 준다. 끈 채로 돌려 끝남이 되면 다시 묻지 못하기 때문이다.
    monkeypatch.setenv("YOMORI_PROVISIONAL_READINGS", "0")
    assert queue.claim(session, get_settings(), utc_now())["task"] is None
    assert session.get(Task, task.id).status == "대기"
    monkeypatch.setenv("YOMORI_PROVISIONAL_READINGS", "1")
    assert queue.claim(session, get_settings(), utc_now())["task"]["id"] == task.id


def test_meaning_i_edited_still_gets_readings(session, notes, table):
    session.add(Kanji(char="学", status="임시", meaning="내 뜻", edited=True))
    session.commit()
    HANDLERS["kanji_meaning"].apply(session, meaning_task(session, "学"), {"meanings": [
        {"char": "学", "meaning": "뜻", "unsure": False}]})
    session.commit()
    assert session.scalar(select(Kanji.meaning).where(Kanji.char == "学")) == "내 뜻"
    assert [row[3] for row in readings(session, "学")] == ["사전", "사전"]


def test_command_fills_from_the_table_without_the_kanji_dictionary(session, tmp_path, monkeypatch, capsys):
    # 한자 사전 없이 단어장과 상용한자표만 있는 폴더를 쓴다.
    monkeypatch.setenv("YOMORI_DATA_DIR", str(tmp_path / "bare"))
    from alembic import command
    from alembic.config import Config
    from conftest import SERVER
    command.upgrade(Config(str(SERVER / "alembic.ini")), "head")
    from yomori.db import make_engine
    from sqlalchemy.orm import Session
    directory = get_settings().dictionary_source_dir
    directory.mkdir(parents=True)
    (directory / "kanjium-kanjidict.txt").write_text(kanjium_line("学", "ガク", "まな（ぶ）") + "\n", encoding="utf-8")
    engine = make_engine()
    with Session(engine) as bare:
        bare.add_all([Kanji(char="学", status="임시"), Kanji(char="叩", status="임시")])
        bare.commit()
        out = run_main(monkeypatch, capsys, "--enqueue")
        assert "한자 사전이 없어" in out and "1자를 채웠다" in out
        assert bare.scalar(select(KanjiReading.written_by).limit(1)) == "사전"
    engine.dispose()

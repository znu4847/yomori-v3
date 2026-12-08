"""표현 노트(`표현/`): 블록 읽기, 단어로 넣기, 다시 넣기, 검사와 노트 고침, 검색과 퀴즈. `specs/note-format.md`의 "표현 노트"."""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from test_admin import BACKEND_OPTIONS
from test_fixes import apply_to_notes, reimport, word
from test_import_run import notes, write  # noqa: F401
from yomori import review
from yomori.agent.kinds import HANDLERS, OutputError
from yomori.config import get_settings
from yomori.importer.example import waiting_words
from yomori.importer.expressions import example_form
from yomori.importer.parse import read_notes
from yomori.importer.run import run_import
from yomori.main import create_app
from yomori.models import Category, Example, Fix, Kanji, Task, Word, WordCategory, WordGloss, WordKanji, WordRelation

PATTERNS = """## 〜ざるを得ない
읽기: ざるをえない
뜻: 하지 않을 수 없다
붙는 꼴: 동사 ない형 (する → せざる)
예문: 雨なので、中止せざるを得ない。 / 비가 와서 중지하지 않을 수 없다.
예문: 上司の頼みなら、引き受けざるを得ない。 / 상사의 부탁이라면 맡지 않을 수 없다.
비슷한 것: 〜ないわけにはいかない, 〜しかない

## 〜ないわけにはいかない
읽기: ないわけにはいかない
뜻: 하지 않을 수는 없다
붙는 꼴: 동사 ない형
예문: 約束したから、行かないわけにはいかない。 / 약속했으니 가지 않을 수는 없다.
비슷한 것: 〜ざるを得ない

## 〜しかない
뜻: ~할 수밖에 없다
붙는 꼴: 동사 사전형
예문: 終電を逃したから、歩いて帰るしかない。 / 막차를 놓쳤으니 걸어서 돌아갈 수밖에 없다.

## 〜に越したことはない
읽기: にこしたことはない
뜻: ~보다 나은 것은 없다, ~하는 것이 제일이다
붙는 꼴: 명사, 동사 사전형, い형용사
비슷한 것: 〜に限る

## 〜を皮切りに
읽기: をかわきりに
뜻: ~을 시작으로
붙는 꼴: 명사
예문: 東京を皮切りに、全国でコンサートを開く。 / 도쿄를 시작으로 전국에서 콘서트를 연다.
"""

IDIOMS = """## 足を引っ張る
읽기: あしをひっぱる
뜻: 발목을 잡다, 방해하다
예문: チームの足を引っ張りたくない。 / 팀의 발목을 잡고 싶지 않다.
비슷한 것: 邪魔をする

## 顔が広い
읽기: かおがひろい
뜻: 발이 넓다
예문: 彼は顔が広いから、誰でも知っている。 / 그는 발이 넓어서 누구든 알고 있다.

## 手を焼く
읽기: てをやく
뜻: 애를 먹다
비슷한 것: 手こずる

## 耳が痛い
읽기: みみがいたい
뜻: 귀가 따갑다
예문: 先生の話は耳が痛い。 / 선생님의 이야기는 귀가 따갑다.

## 気が置けない
읽기: きがおけない
뜻: 허물없다
예문: 気が置けない友達と旅行した。 / 허물없는 친구와 여행했다.
비슷한 것: 気さく
"""


@pytest.fixture
def client(session):
    with TestClient(create_app(), backend_options=BACKEND_OPTIONS) as client:
        yield client


def put(notes, patterns=PATTERNS, idioms=IDIOMS):
    write(notes, "표현/문형.md", patterns)
    write(notes, "표현/관용구.md", idioms)


def examples(session, item):
    return [(row.sentence, row.korean, row.written_by, row.note_order, row.form) for row in session.scalars(
        select(Example).where(Example.word_id == item.id).order_by(Example.note_order, Example.id)
    )]


def similar_pairs(session):
    """관계의 짝. 두 단어의 순서는 따지지 않는다."""
    return {
        (frozenset((relation.word_a.surface, relation.word_b.surface)), relation.kind, relation.created_by)
        for relation in session.scalars(select(WordRelation))
    }


def pair(one, other, kind="유의", by="나"):
    return frozenset((one, other)), kind, by


# 읽기

def test_blocks_are_read_leniently(tmp_path):
    folder = tmp_path / "notes"
    write(folder, "표현/문형.md", (
        "## 〜ざるを得ない\n읽기 :ざるをえない\n뜻：하지 않을 수 없다\n붙는꼴: 동사 ない형\n\n"
        "예문:雨なので、中止せざるを得ない。/비가 와서 중지하지 않을 수 없다.\n"
        "예문 ： 雨でも行く。 ／ 비가 와도 간다.\n비슷한것 : ～ないわけにはいかない，~しかない\n\n"
        "##~しかない\n- 뜻: ~할 수밖에 없다\n\n---\n## 〜 に 限る\n뜻: ~이 제일이다\n읽기: 〜にかぎる\n"
        "## 〜ばかり\n뜻: 막 ~했다\n예문: さっき着いたばかりだ。\n"
    ))
    notes = read_notes(folder)
    words = {line.surface: line for note in notes.expressions for line in note.words}
    assert list(words) == ["〜ざるを得ない", "〜しかない", "〜に限る", "〜ばかり"]
    must = words["〜ざるを得ない"]
    assert (must.reading, must.glosses, must.file, must.line) == ("ざるをえない", ["하지 않을 수 없다"], "표현/문형.md", 1)
    block = must.expression
    assert block.pattern.value == "동사 ない형" and block.pattern.line == 4
    assert [(example.sentence, example.korean) for example in block.examples] == [
        ("雨なので、中止せざるを得ない。", "비가 와서 중지하지 않을 수 없다."), ("雨でも行く。", "비가 와도 간다."),
    ]
    assert block.similar == ["〜ないわけにはいかない", "〜しかない"]
    # 가나만으로 된 표현은 읽기를 적지 않아도 된다. 빈자리를 뺀 표기가 읽기다.
    assert (words["〜しかない"].reading, words["〜しかない"].glosses) == ("しかない", ["~할 수밖에 없다"])
    # 읽기의 물결은 빼고, 제목 안의 공백은 지운다. 한국어가 없는 예문도 된다.
    assert words["〜に限る"].reading == "にかぎる"
    assert [(e.sentence, e.korean) for e in words["〜ばかり"].expression.examples] == [("さっき着いたばかりだ。", "")]
    assert notes.unreadable == []
    assert [(fixed["line"], fixed["fix"]) for fixed in notes.fixed] == [
        (10, "제목의 공백"), (10, "물결"), (14, "제목의 공백"),
    ]
    assert notes.categories == [] and [note.category for note in notes.expressions] == ["문형"]


def test_what_cannot_be_read_is_kept_as_unreadable(tmp_path):
    folder = tmp_path / "notes"
    write(folder, "표현/관용구.md", (
        "머리말\n"
        "## 足を引っ張る\n뜻: 방해하다\n"
        "## 顔が広い\n읽기: かおがひろい\n뜻: 발이 넓다\n읽기: かおがひろし\n붙는 꼴: 하나\n붙는 꼴: 둘\n"
        "메모: 칸이 아니다\n그냥 적은 줄\n### 소제목\n예문: 顔が広い人。 / \n예문: 얼굴이 넓다\n"
        "## 手 を 焼く (애먹다)\n뜻: 애를 먹다\n"
        "## 耳が痛い\n읽기: 耳がいたい\n뜻: 귀가 따갑다\n"
        "## 気が置けない\n읽기: きがおけない\n뜻:\n"
    ))
    notes = read_notes(folder)
    words = [line.surface for note in notes.expressions for line in note.words]
    assert words == ["顔が広い"]
    face = notes.expressions[0].words[0]
    # `###` 아래의 줄은 앞 블록에 붙지 않는다.
    assert face.expression.pattern.value == "하나" and face.expression.examples == []
    assert [(item["line"], item["end_line"], item["reason"]) for item in notes.unreadable] == [
        (1, 1, "표현 밖의 줄"),
        (2, 3, "한자가 든 표현에 읽기가 없다"),
        (7, 7, "읽기가 이미 있다"),
        (9, 9, "붙는 꼴이 이미 있다. 한 줄에 적는다"),
        (10, 10, "모르는 칸"),
        (11, 11, "칸 이름이 없다. `뜻: …`처럼 적는다"),
        (12, 14, "모르는 제목. 표현은 `## `로 적는다"),
        (15, 16, "제목이 표현이 아니다. 한자, 가나, 〜로 적는다"),
        (17, 19, "읽기가 가나가 아니다"),
        (20, 22, "뜻이 없다"),
    ]
    # 블록 전체를 버린 곳은 그 줄들의 글을 그대로 남긴다.
    assert notes.unreadable[-1]["text"] == "## 気が置けない\n읽기: きがおけない\n뜻:"


def test_other_headings_cut_the_block(tmp_path):
    folder = tmp_path / "notes"
    write(folder, "표현/문형.md", (
        "## 〜ものの\n읽기: ものの\n뜻: ~이지만\n"
        "### 〜ものを\n읽기: ものを\n뜻: ~인 것을\n예문: 来ればいいものを。 / 오면 좋을 것을.\n"
        "## 〜ものか\n뜻: ~할까 보냐\n"
    ))
    notes = read_notes(folder)
    words = [(line.surface, line.reading, line.glosses, len(line.expression.examples))
             for note in notes.expressions for line in note.words]
    assert words == [("〜ものの", "ものの", ["~이지만"], 0), ("〜ものか", "ものか", ["~할까 보냐"], 0)]
    assert [(item["line"], item["end_line"]) for item in notes.unreadable] == [(4, 7)]


def test_example_is_split_at_the_slash_before_korean(tmp_path):
    folder = tmp_path / "notes"
    write(folder, "표현/문형.md", (
        "## 〜にあたって\n읽기: にあたって\n뜻: ~에 즈음하여\n"
        "예문: 3/5の開店にあたって挨拶する。 / 3월 5일 개점에 즈음하여 인사한다.\n"
        "예문: 開店にあたって。/개점에 / 즈음하여.\n"
        "예문: 3/5の開店にあたって。\n"
        "예문: 開店にあたって。 / \n"
        "## 〜しかない\n읽기: 〜しか ない\n뜻: 밖에 없다\n"
        "## 〜を問わず\n읽기: を問わず\n뜻: ~을 불문하고\n"
    ))
    notes = read_notes(folder)
    line = notes.expressions[0].words[0]
    assert [(e.sentence, e.korean) for e in line.expression.examples] == [
        ("3/5の開店にあたって挨拶する。", "3월 5일 개점에 즈음하여 인사한다."),
        ("開店にあたって。", "개점에 / 즈음하여."),
        ("3/5の開店にあたって。", ""),
        ("開店にあたって。", ""),
    ]
    assert notes.expressions[0].words[1].reading == "しかない"
    # 읽기에 한자를 적은 블록은 그 까닭으로 남는다.
    assert [(item["line"], item["reason"]) for item in notes.unreadable] == [(11, "읽기가 가나가 아니다")]


def test_example_form_marks_the_expression():
    assert example_form("〜ざるを得ない", "雨なので、中止せざるを得ない。") == "ざるを得ない"
    assert example_form("足を引っ張る", "チームの足を引っ張りたくない。") == "足を引っ張"
    assert example_form("〜ば〜ほど", "読めば読むほど面白い。") == "ほど"
    assert example_form("顔が広い", "知らない。") == ""


# 넣기

def test_expressions_are_imported_as_words(session, notes, client):
    write(notes, "0001.md", "## 足 발 족\n0001\n### 훈독\n足 あし 발\n### 음\nそく\n### 훈\n足 あし\n")
    write(notes, "어휘/동작.md", "手こずる てこずる 애먹다\n")
    put(notes)
    run = run_import(session, get_settings())
    assert run.report["counts"]["word"]["created"] == 12
    assert run.report["unreadable"] == [] and run.report["fixed"] == []

    must = word(session, "〜ざるを得ない", "ざるをえない")
    assert (must.source, must.pattern, must.similar) == (
        "표현 노트", "동사 ない형 (する → せざる)", ["〜ないわけにはいかない", "〜しかない"],
    )
    assert examples(session, must) == [
        ("雨なので、中止せざるを得ない。", "비가 와서 중지하지 않을 수 없다.", "나", 1, "ざるを得ない"),
        ("上司の頼みなら、引き受けざるを得ない。", "상사의 부탁이라면 맡지 않을 수 없다.", "나", 2, "ざるを得ない"),
    ]
    only = word(session, "〜しかない", "しかない")
    assert only.source == "표현 노트" and only.similar is None
    # 카테고리는 파일 이름이다.
    names = {name for (name,) in session.execute(
        select(Category.name).join(WordCategory).where(WordCategory.word_id == must.id)
    )}
    assert names == {"문형"}
    # 한자 연결은 빈자리를 센 자리에 붙는다. 足은 카드의 훈으로 훈독이 된다.
    pull = word(session, "足を引っ張る", "あしをひっぱる")
    links = [(link.kanji.char, link.position, link.reading_type) for link in session.scalars(
        select(WordKanji).where(WordKanji.word_id == pull.id).order_by(WordKanji.position)
    )]
    assert links == [("足", 1, "훈독"), ("引", 3, "모름"), ("張", 5, "모름")]
    gain = [(link.kanji.char, link.position) for link in session.scalars(
        select(WordKanji).where(WordKanji.word_id == must.id)
    )]
    assert gain == [("得", 5)]
    assert session.scalar(select(Kanji).where(Kanji.char == "得")).status == "임시"
    # 사전에 없다는 것만으로 확인 필요를 붙이지 않는다.
    assert not must.needs_review and not pull.needs_review
    # 비슷한 것: 서로 가리키는 짝은 한 줄, 단어장에 있는 것(어휘 노트의 手こずる)에도 잇는다. 없는 것은 글로 남는다.
    assert similar_pairs(session) == {
        pair("〜ざるを得ない", "〜ないわけにはいかない"), pair("〜ざるを得ない", "〜しかない"), pair("手を焼く", "手こずる"),
    }
    detail = client.get(f"/api/words/{must.id}").json()
    assert detail["source"] == "표현 노트" and detail["pattern"] == "동사 ない형 (する → せざる)"
    assert [item["sentence"] for item in detail["examples"]] == [
        "雨なので、中止せざるを得ない。", "上司の頼みなら、引き受けざるを得ない。",
    ]
    assert detail["examples"][0] == {
        "sentence": "雨なので、中止せざるを得ない。", "reading": "", "korean": "비가 와서 중지하지 않을 수 없다.",
        "form": "ざるを得ない", "written_by": "나", "unsure": False,
    }
    assert [(item["text"], [card["surface"] for card in item["words"]]) for item in detail["similar"]] == [
        ("〜ないわけにはいかない", ["〜ないわけにはいかない"]), ("〜しかない", ["〜しかない"]),
    ]
    assert {item["word"]["surface"] for item in detail["relations"]["유의"]} == {"〜ないわけにはいかない", "〜しかない"}
    pulled = client.get(f"/api/words/{pull.id}").json()
    assert pulled["similar"] == [{"text": "邪魔をする", "words": []}]
    plain = client.get(f"/api/words/{word(session, '手こずる', 'てこずる').id}").json()
    assert (plain["pattern"], plain["examples"], plain["similar"]) == (None, [], [])

    # 같은 폴더로 다시 넣으면 만든 것도 고친 것도, 달라진 작업도, 새 후보도 없다.
    assert reimport(session) == (0, 0, 0, 0)


def test_reimport_changes_only_the_changed_block(session, notes):
    put(notes)
    run_import(session, get_settings())
    face = word(session, "顔が広い", "かおがひろい")
    before = {row.id: row.updated_at for row in session.scalars(select(Example))}

    put(notes, idioms=IDIOMS.replace("뜻: 발이 넓다", "뜻: 발이 넓다, 아는 사람이 많다"))
    run = run_import(session, get_settings())
    assert (run.created, run.updated) == (0, 1)
    assert run.report["counts"]["word"]["updated"] == 1
    session.expire_all()
    assert list(session.scalars(select(WordGloss.gloss).where(WordGloss.word_id == face.id).order_by(WordGloss.position))) == [
        "발이 넓다", "아는 사람이 많다",
    ]
    # 다른 표현의 예문은 건드리지 않았다.
    assert {row.id: row.updated_at for row in session.scalars(select(Example))} == before

    # 블록을 지워도 단어는 지우지 않는다. 노트의 다른 것과 같다.
    idioms = IDIOMS.replace("뜻: 발이 넓다", "뜻: 발이 넓다, 아는 사람이 많다").split("## 手を焼く")[0]
    put(notes, idioms=idioms)
    run = run_import(session, get_settings())
    assert (run.created, run.updated) == (0, 0)
    assert word(session, "手を焼く", "てをやく") is not None

    # 예문을 바꾸면 그 표현의 노트 예문만 노트에 맞춘다. 붙는 꼴을 지우면 비워진다.
    changed = PATTERNS.replace("예문: 上司の頼みなら、引き受けざるを得ない。 / 상사의 부탁이라면 맡지 않을 수 없다.\n", "")
    changed = changed.replace("붙는 꼴: 명사\n", "")
    put(notes, patterns=changed, idioms=idioms)
    run = run_import(session, get_settings())
    assert (run.created, run.updated) == (0, 2)
    assert [row[0] for row in examples(session, word(session, "〜ざるを得ない", "ざるをえない"))] == ["雨なので、中止せざるを得ない。"]
    assert word(session, "〜を皮切りに", "をかわきりに").pattern is None
    assert reimport(session) == (0, 0, 0, 0)


def test_my_edits_survive_and_late_similar_is_linked(session, notes):
    put(notes, idioms="")
    run_import(session, get_settings())
    must = word(session, "〜ざるを得ない", "ざるをえない")
    must.edited = True
    first = session.scalars(select(Example).where(Example.word_id == must.id).order_by(Example.note_order)).first()
    first.korean, first.edited = "비가 와서 중지할 수밖에 없다.", True
    session.commit()

    put(notes, patterns=PATTERNS.replace("동사 ない형 (する → せざる)", "동사 ない형").replace(
        "## 〜しかない", "## 〜に限る\n읽기: にかぎる\n뜻: ~이 제일이다\n\n## 〜しかない"), idioms="")
    run = run_import(session, get_settings())
    must = word(session, "〜ざるを得ない", "ざるをえない")
    assert must.pattern == "동사 ない형 (する → せざる)"
    assert examples(session, must)[0][1] == "비가 와서 중지할 수밖에 없다."
    kept = {(item["kind"], item["label"]) for item in run.report["kept_edited"]}
    assert ("word", "〜ざるを得ない ざるをえない") in kept
    # 나중에 들어온 표현(〜に限る)에 그때 잇는다.
    assert pair("〜に越したことはない", "〜に限る") in similar_pairs(session)


def test_words_from_elsewhere_become_expressions_and_back(session, notes):
    # 화면에서 넣은 단어를 나중에 블록으로 적으면 표현이다.
    session.add(Word(surface="手を焼く", reading="てをやく", source="화면 입력"))
    session.commit()
    write(notes, "어휘/동작.md", "顔が広い かおがひろい 발이 넓다\n")
    put(notes, patterns="")
    run_import(session, get_settings())
    assert word(session, "手を焼く", "てをやく").source == "표현 노트"
    face = word(session, "顔が広い", "かおがひろい")
    assert face.source == "표현 노트" and examples(session, face)
    # 블록을 지우면 어휘 노트의 단어로 돌아가고, 표현에서 온 예문은 비워진다.
    put(notes, patterns="", idioms=IDIOMS.replace("## 顔が広い", "## 顔が広すぎる"))
    run_import(session, get_settings())
    face = word(session, "顔が広い", "かおがひろい")
    assert (face.source, face.pattern, face.similar, examples(session, face)) == ("어휘 노트", None, None, [])
    assert reimport(session) == (0, 0, 0, 0)


def test_agent_relation_on_the_pair_becomes_mine(session, notes):
    put(notes, patterns=PATTERNS.split("## 〜ないわけにはいかない")[0] + "## 〜しかない\n뜻: ~할 수밖에 없다\n", idioms="")
    # 비슷한 것을 적기 전에 에이전트가 이어 둔 짝
    write(notes, "표현/문형.md", PATTERNS.split("## 〜ないわけにはいかない")[0].replace("비슷한 것: 〜ないわけにはいかない, 〜しかない\n", "")
          + "## 〜しかない\n뜻: ~할 수밖에 없다\n")
    run_import(session, get_settings())
    must, only = word(session, "〜ざるを得ない", "ざるをえない"), word(session, "〜しかない", "しかない")
    a, b = sorted((must.id, only.id))
    session.add(WordRelation(word_a_id=a, word_b_id=b, kind="동의", note="", created_by="에이전트"))
    session.commit()
    put(notes, patterns=PATTERNS.split("## 〜ないわけにはいかない")[0] + "## 〜しかない\n뜻: ~할 수밖에 없다\n", idioms="")
    run_import(session, get_settings())
    session.expire_all()
    relation, = session.scalars(select(WordRelation))
    assert (relation.kind, relation.created_by) == ("동의", "나")


def test_expressions_and_other_notes_live_together(session, notes):
    # 같은 이름의 어휘 노트와 표현 노트. 카드와 어휘 노트의 넣기가 그대로다.
    write(notes, "0001.md", "## 勘 헤아릴 감\n0001\n### 음독\n勘案 かんあん 감안\n### 음\nかん\n")
    write(notes, "어휘/문형.md", "とっくに 벌써\n")
    write(notes, "표현/문형.md", "## 〜しかない\n뜻: ~할 수밖에 없다\n## 〜しかない\n뜻: ~할 수밖에 없다\n")
    run = run_import(session, get_settings())
    assert run.report["counts"]["word"]["created"] == 3
    # 카드는 다섯 장씩 한 작업에 묶인다(23). 노트의 이름으로 카드를 가른다.
    tasks = session.scalars(select(Task).where(Task.kind == "check_words")).all()
    cards = {(task.id, card["card"]): card.get("note") for task in tasks for card in task.input["cards"]}
    assert sorted(cards.values(), key=str) == sorted([None, "문형", "표현/문형"], key=str)
    rows = {cards[task.id, row["card"]]: row for task in tasks for row in task.input["words"]}
    row = rows["표현/문형"]
    assert (row["surface"], row["pattern"], row["examples"]) == ("〜しかない", "", [])
    assert "pattern" not in rows["문형"]
    only = word(session, "〜しかない", "しかない")
    assert only.review_note == "같은 표현 노트(문형)에 두 번 적혀 있다"
    # 카테고리 문형은 하나이고 두 단어에 붙는다.
    assert session.scalars(select(Category.name)).all().count("문형") == 1


def test_dictionary_is_looked_up_without_the_gap(session, notes):
    write(notes, "표현/기타.md", "## 〜勘案\n읽기: かんなん\n뜻: 감안\n")
    run_import(session, get_settings())
    item = word(session, "〜勘案", "かんなん")
    assert [(fix.field, fix.reason) for fix in review.fixes_of(session, item, only_open=True)] == [("읽기", "사전의 읽기: かんあん")]


def test_agent_does_not_write_examples_for_expressions(session, notes):
    put(notes)
    write(notes, "어휘/동작.md", "手こずる てこずる 애먹다\n")
    run_import(session, get_settings())
    asked = [row["surface"] for task in session.scalars(select(Task).where(Task.kind == "example"))
             for row in task.input["words"]]
    assert asked == ["手こずる"]
    # 예문 작업이 끝난 뒤에도 표현은 올라가지 않는다.
    session.execute(Task.__table__.delete())
    session.commit()
    assert [row["surface"] for _, row in waiting_words(session)] == ["手こずる"]


# 검색과 퀴즈

def test_search_finds_expressions_without_the_gap(session, notes, client):
    put(notes)
    run_import(session, get_settings())
    for query, first in [("ざるを得ない", "〜ざるを得ない"), ("~ざるを得ない", "〜ざるを得ない"), ("得ない", "〜ざるを得ない"),
                         ("足", "足を引っ張る"), ("しかない", "〜しかない"), ("~할 수밖에", "〜しかない"),
                         ("～しかない", "〜しかない")]:
        found = client.get("/api/search", params={"q": query}).json()["words"]
        assert found and found[0]["surface"] == first, query
    exact = client.get("/api/search", params={"q": "ざるを得ない"}).json()["words"]
    assert [card["surface"] for card in exact] == ["〜ざるを得ない"]


def test_quiz_leaves_expressions_out_of_reading_and_surface(session, notes, client, monkeypatch):
    put(notes)
    write(notes, "어휘/동작.md", "手こずる てこずる 애먹다\n勘案 かんあん 감안\n")
    run_import(session, get_settings())
    session.execute(Task.__table__.delete())
    for item in session.scalars(select(Word)):
        item.agent_done, item.needs_review = True, False
    session.commit()
    # 읽기의 오답은 단어가 적으면 만들지 못한다. 오답 만들기를 바꿔 끼워 어느 단어를 내는지만 본다.
    from yomori.api import quiz
    monkeypatch.setattr(quiz, "can_make", lambda *args: True)
    monkeypatch.setattr(quiz, "wrong_readings", lambda *args: ["あ", "い", "う"])
    book = quiz.Wordbook(session)
    every = list(book.entries.values())
    assert {entry.surface for entry in quiz._maker("reading", book, every).askable} == {"手こずる", "勘案"}
    surface = quiz._maker("surface", book, every)
    expressions = {entry.id for entry in every if entry.expression}
    assert len(expressions) == 10 and not expressions & set(surface.frames)
    assert {entry.surface for entry in quiz._maker("meaning", book, every).askable} >= {"〜ざるを得ない", "足を引っ張る"}
    questions = client.post("/api/quiz", json={"type": "reading", "count": 20}).json()["questions"]
    assert {question["surface"] for question in questions} == {"手こずる", "勘案"}


# 검사와 노트 고침

def agent_check(session, note, suspects):
    """`check_words`의 답을 지어내 넣는다. Hermes를 부르지 않는다."""
    task = check_task(session, note)
    HANDLERS["check_words"].check(task, {"suspects": suspects})
    HANDLERS["check_words"].apply(session, task, {"suspects": suspects})
    session.commit()
    return task


def check_task(session, note):
    """그 노트의 카드가 든 check_words 작업. 카드는 다섯 장씩 한 작업에 묶인다(23)."""
    return next(task for task in session.scalars(select(Task).where(Task.kind == "check_words"))
                if any(card.get("note") == note for card in task.input["cards"]))


def ref_of(task, surface):
    return next(row["ref"] for row in task.input["words"] if row["surface"] == surface)


def test_check_words_sees_pattern_and_examples(session, notes):
    put(notes)
    run_import(session, get_settings())
    task = check_task(session, "표현/문형")
    row = next(row for row in task.input["words"] if row["surface"] == "〜ざるを得ない")
    assert row["pattern"] == "동사 ない형 (する → せざる)"
    assert row["examples"] == [
        "雨なので、中止せざるを得ない。 / 비가 와서 중지하지 않을 수 없다.",
        "上司の頼みなら、引き受けざるを得ない。 / 상사의 부탁이라면 맡지 않을 수 없다.",
    ]
    ref = row["ref"]
    bad = [
        {"ref": ref, "field": "example", "reason": "이유", "suggestion": ""},
        {"ref": ref, "field": "example", "example": 3, "reason": "이유", "suggestion": ""},
        {"ref": ref, "field": "reading", "example": 1, "reason": "이유", "suggestion": ""},
    ]
    for suspect in bad:
        with pytest.raises(OutputError):
            HANDLERS["check_words"].check(task, {"suspects": [suspect]})


def test_fix_an_example_changes_only_that_line(session, notes, client):
    put(notes, patterns=PATTERNS.replace("中止せざるを得ない", "中止しざるを得ない").replace("\n", "\r\n"))
    run_import(session, get_settings())
    task = agent_check(session, "표현/문형", [])
    ref = ref_of(task, "〜ざるを得ない")
    agent_check(session, "표현/문형", [{
        "ref": ref, "field": "example", "example": 1, "reason": "する동사는 せざる로 붙는다",
        "suggestion": "雨なので、中止せざるを得ない。 / 비가 와서 중지하지 않을 수 없다.",
    }])
    must = word(session, "〜ざるを得ない", "ざるをえない")
    fix, = review.fixes_of(session, must, only_open=True)
    assert (fix.field, fix.current) == ("예문", "雨なので、中止しざるを得ない。 / 비가 와서 중지하지 않을 수 없다.")
    assert must.review_note == "예문(雨なので、中止しざるを得ない。): する동사는 せざる로 붙는다 (제안: 雨なので、中止せざるを得ない。 / 비가 와서 중지하지 않을 수 없다.)"
    shown = client.get(f"/api/words/{must.id}").json()["fixes"]
    assert [(item["field"], item["current"], item["fixable"]) for item in shown] == [("예문", fix.current, True)]

    before = (notes / "표현" / "문형.md").read_bytes()
    answer = client.post(f"/api/fixes/{fix.id}/apply", json={"value": fix.suggestion})
    assert answer.status_code == 200 and answer.json()["note_status"] == "대기"
    assert examples(session, must)[0][:2] == ("雨なので、中止せざるを得ない。", "비가 와서 중지하지 않을 수 없다.")
    assert apply_to_notes(notes, client) == ["apply"]
    after = (notes / "표현" / "문형.md").read_bytes()
    changed = [(old, new) for old, new in zip(before.split(b"\r\n"), after.split(b"\r\n")) if old != new]
    assert changed == [(
        "예문: 雨なので、中止しざるを得ない。 / 비가 와서 중지하지 않을 수 없다.".encode(),
        "예문: 雨なので、中止せざるを得ない。 / 비가 와서 중지하지 않을 수 없다.".encode(),
    )]
    assert len(before.split(b"\r\n")) == len(after.split(b"\r\n"))
    # 이어진 넣기는 조용하다. 한 번 더 돌려도 같다.
    assert reimport(session) == (0, 0, 0, 0)
    assert reimport(session) == (0, 0, 0, 0)
    assert review.fixes_of(session, word(session, "〜ざるを得ない", "ざるをえない"), only_open=True) == []


def test_fix_pattern_gloss_reading_and_title_of_a_block(session, notes, client):
    patterns = PATTERNS.replace("붙는 꼴: 동사 ない형 (する → せざる)", "붙는 꼴 :  동사 ない형 (する → せざる)  ")
    patterns = patterns.replace("읽기: をかわきりに", "읽기: をかわぎりに")
    put(notes, patterns=patterns)
    run_import(session, get_settings())
    task = agent_check(session, "표현/문형", [])
    suspects = [
        {"ref": ref_of(task, "〜ざるを得ない"), "field": "pattern", "reason": "する는 せ로 바뀐다", "suggestion": "동사 ない형 (する → せ)"},
        {"ref": ref_of(task, "〜を皮切りに"), "field": "reading", "reason": "탁음이 아니다", "suggestion": "をかわきりに"},
        {"ref": ref_of(task, "〜しかない"), "field": "gloss", "reason": "물결", "suggestion": "할 수밖에 없다"},
        {"ref": ref_of(task, "〜しかない"), "field": "surface", "reason": "제목", "suggestion": "～ほかない"},
    ]
    agent_check(session, "표현/문형", suspects)
    before = (notes / "표현" / "문형.md").read_text()

    def apply(surface, reading, field):
        item = word(session, surface, reading)
        fix = next(fix for fix in review.fixes_of(session, item, only_open=True) if fix.field == field)
        return client.post(f"/api/fixes/{fix.id}/apply", json={"value": fix.suggestion})

    assert apply("〜ざるを得ない", "ざるをえない", "붙는 꼴").status_code == 200
    assert word(session, "〜ざるを得ない", "ざるをえない").pattern == "동사 ない형 (する → せ)"
    assert apply("〜を皮切りに", "をかわぎりに", "읽기").json()["merged"] is False
    assert word(session, "〜を皮切りに", "をかわきりに").pattern == "명사"
    assert apply("〜しかない", "しかない", "뜻").status_code == 200
    # 가나만으로 된 표현의 표기를 고치면 읽기도 따라간다(읽기 줄이 없다). 물결은 〜로 맞춘다.
    answer = apply("〜しかない", "しかない", "표기")
    assert answer.status_code == 200
    moved = word(session, "〜ほかない", "ほかない")
    assert moved is not None and moved.id == answer.json()["word_id"]

    assert apply_to_notes(notes, client) == ["apply"] * 4
    after = (notes / "표현" / "문형.md").read_text()
    changed = [(old, new) for old, new in zip(before.split("\n"), after.split("\n")) if old != new]
    assert changed == [
        ("붙는 꼴 :  동사 ない형 (する → せざる)  ", "붙는 꼴 :  동사 ない형 (する → せ)  "),
        ("## 〜しかない", "## 〜ほかない"),
        ("뜻: ~할 수밖에 없다", "뜻: 할 수밖에 없다"),
        ("읽기: をかわぎりに", "읽기: をかわきりに"),
    ]
    assert reimport(session) == (0, 0, 0, 0)


def test_block_lines_that_cannot_be_fixed_from_the_app(session, notes, client):
    patterns = (
        "## 〜にすぎない\n읽기: にすぎない\n뜻: ~에 불과하다\n뜻: ~일 뿐이다\n\n"
        "## 〜に限る\n읽기: にかぎる\n뜻: 최고다\n\n"
        "## 〜に尽きる\n읽기: につきる\n뜻: 최고다\n붙는 꼴: 명사\n"
    )
    put(notes, patterns=patterns, idioms="")
    run_import(session, get_settings())
    task = agent_check(session, "표현/문형", [])
    agent_check(session, "표현/문형", [
        {"ref": ref_of(task, "〜にすぎない"), "field": "gloss", "reason": "줄", "suggestion": "~에 불과하다"},
        {"ref": ref_of(task, "〜に限る"), "field": "gloss", "reason": "같은 줄", "suggestion": "~이 제일이다"},
        {"ref": ref_of(task, "〜に限る"), "field": "pattern", "reason": "없음", "suggestion": "명사"},
    ])
    before = (notes / "표현" / "문형.md").read_bytes()

    def attempt(surface, reading, field):
        item = word(session, surface, reading)
        fix = next(fix for fix in review.fixes_of(session, item, only_open=True) if fix.field == field)
        return client.post(f"/api/fixes/{fix.id}/apply", json={"value": fix.suggestion})

    # 뜻이 여러 줄이면 어느 줄을 고칠지 정하지 않는다.
    answer = attempt("〜にすぎない", "にすぎない", "뜻")
    assert answer.status_code == 409 and "여러 줄" in answer.json()["message"]
    # 다른 블록에 글자까지 같은 줄(`뜻: 최고다`)이 있으면 가릴 수 없다(14의 규칙).
    answer = attempt("〜に限る", "にかぎる", "뜻")
    assert answer.status_code == 409 and "가릴 수 없다" in answer.json()["message"]
    # 붙는 꼴의 줄이 없는 블록에 줄을 더하지 않는다.
    answer = attempt("〜に限る", "にかぎる", "붙는 꼴")
    assert answer.status_code == 409 and "옵시디언에서 적는다" in answer.json()["message"]
    # 물린 고침은 데이터베이스도 노트도 바꾸지 않는다.
    assert (notes / "표현" / "문형.md").read_bytes() == before
    assert word(session, "〜に限る", "にかぎる").pattern is None
    assert client.get("/api/fixes/pending").json()["items"] == []


def test_a_hand_edited_block_line_is_not_touched(session, notes, client):
    put(notes)
    run_import(session, get_settings())
    task = agent_check(session, "표현/관용구", [])
    agent_check(session, "표현/관용구", [
        {"ref": ref_of(task, "耳が痛い"), "field": "example", "example": 1, "reason": "이유",
         "suggestion": "先生の話は耳が痛い。 / 선생님의 말씀은 귀가 따갑다."},
    ])
    item = word(session, "耳が痛い", "みみがいたい")
    fix, = review.fixes_of(session, item, only_open=True)
    assert client.post(f"/api/fixes/{fix.id}/apply", json={"value": fix.suggestion}).status_code == 200
    # 승인한 뒤 내가 옵시디언에서 그 줄을 다르게 고쳤다. 명령은 건드리지 않는다.
    hand = IDIOMS.replace("예문: 先生の話は耳が痛い。 / 선생님의 이야기는 귀가 따갑다.", "예문: 先生の話は耳が痛い。 / 선생님 말이 귀가 따갑다.")
    write(notes, "표현/관용구.md", hand)
    assert apply_to_notes(notes, client) == ["failed"]
    assert (notes / "표현" / "관용구.md").read_text() == hand
    assert session.scalar(select(Fix.note_status).where(Fix.id == fix.id)) == "적용 못 함"


def test_confirm_on_one_example_leaves_the_other(session, notes, client):
    put(notes)
    run_import(session, get_settings())
    task = agent_check(session, "표현/문형", [])
    ref = ref_of(task, "〜ざるを得ない")
    agent_check(session, "표현/문형", [
        {"ref": ref, "field": "example", "example": 1, "reason": "하나", "suggestion": ""},
        {"ref": ref, "field": "example", "example": 2, "reason": "하나", "suggestion": ""},
    ])
    must = word(session, "〜ざるを得ない", "ざるをえない")
    first, second = review.fixes_of(session, must, only_open=True)
    assert first.current != second.current
    assert client.post(f"/api/fixes/{first.id}/confirm").json()["needs_review"] is True
    assert [fix.id for fix in review.fixes_of(session, must, only_open=True)] == [second.id]
    # 맞다고 한 예문은 같은 이유로 다시 의심하지 않는다.
    agent_check(session, "표현/문형", [{"ref": ref, "field": "example", "example": 1, "reason": "하나", "suggestion": ""}])
    assert [fix.id for fix in review.fixes_of(session, must, only_open=True)] == [second.id]


@pytest.mark.parametrize(("raw", "field", "value", "after"), [
    ("﻿## 〜しかない", "표기", "〜ほかない", "﻿## 〜ほかない"),
    ("##〜しかない  ", "표기", "〜ほかない", "##〜ほかない  "),
    ("- 뜻 ：  하지 않을 수 없다 ", "뜻", "할 수밖에 없다", "- 뜻 ：  할 수밖에 없다 "),
    ("붙는꼴: 명사", "붙는 꼴", "명사, 동사 사전형", "붙는꼴: 명사, 동사 사전형"),
    ("예문: 雨だ。 / 비다.", "예문", "雨だ。 / 비가 온다.", "예문: 雨だ。 / 비가 온다."),
    ("읽기: ざるをえない", "읽기", "ざるをえぬ", "읽기: ざるをえぬ"),
    # 칸이 다르거나 값이 그 칸으로 읽히지 않으면 고치지 않는다.
    ("뜻: 하지 않을 수 없다", "읽기", "ざるをえない", None),
    ("예문: 雨だ。 / 비다.", "예문", "비가 온다.", None),
])
def test_edit_block_line_changes_only_the_value(raw, field, value, after):
    from yomori.notefix import edit_block_line
    assert edit_block_line(raw, field, value) == after


def test_downgrade_keeps_one_example_per_word(database):
    from alembic import command
    config, engine = database
    from sqlalchemy.orm import Session
    with Session(engine) as session:
        item = Word(surface="〜しかない", reading="しかない", source="표현 노트", needs_review=True)
        session.add(item)
        session.flush()
        session.add_all([
            Example(word=item, sentence="a。", reading="", korean="", form="", written_by="나", note_order=1),
            Example(word=item, sentence="b。", reading="", korean="", form="", written_by="나"),
            Example(word=item, sentence="c。", reading="", korean="", form="", written_by="나"),
            Fix(word=item, field="예문", current="a。", reason="이유", note="이유", found_by="에이전트"),
        ])
        session.commit()
        word_id = item.id
    command.downgrade(config, "0007")
    with engine.connect() as connection:
        from sqlalchemy import text
        assert connection.execute(text("SELECT sentence FROM example")).scalars().all() == ["b。"]
        assert connection.execute(text("SELECT source, needs_review FROM word WHERE id = :id"), {"id": word_id}).one() == ("어휘 노트", 0)
        assert connection.execute(text("SELECT count(*) FROM fix")).scalar() == 0
    command.upgrade(config, "head")

"""화면에서 표현 넣기(`POST /api/intake/expression`)와 표현만 모아 보는 목록(`GET /api/expressions`).

`specs/workflow.md`의 "화면에서 표현을 넣는 과정"과 `specs/api.md`의 "표현 등록", "표현 목록"을 따른다.
"""
from alembic import command
from sqlalchemy import select, text

from test_expressions import PATTERNS
from test_import_run import write
from test_intake import answer, claim, client, clock, meanings, progress  # noqa: F401
from yomori.api.quiz import _words
from yomori.config import get_settings
from yomori.importer.expressions import is_expression
from yomori.importer.run import run_import
from yomori.models import Category, Example, Intake, Task, Word, WordCategory, WordGloss, WordRelation

EXPRESSION = {
    "surface": "～ざるを得ない", "reading": "ざるをえない", "glosses": ["하지 않을 수 없다, 해야만 한다"],
    "pattern": " 동사 ない형  (する → せざる) ",
    "examples": [
        {"sentence": "雨なので、中止せざるを得ない。", "korean": "비가 와서 중지하지 않을 수 없다."},
        {"sentence": "", "korean": ""},
        {"sentence": "上司の頼みなら、引き受けざるを得ない。", "korean": ""},
    ],
    "similar": ["〜ないわけにはいかない", "~しかない, 〜ざるを得ない"],
}


def post(client, body):
    return client.post("/api/intake/expression", json=body)


def add(client, body):
    response = post(client, body)
    assert response.status_code == 200, response.text
    return response.json()


def finish(client, session):
    """화면 입력의 작업을 끝까지 돌린다. 에이전트의 답은 정해 둔 것이다."""
    while True:
        task = client.post("/api/agent/tasks/claim").json()["task"]
        if task is None or task["kind"] == "example":
            break
        if task["kind"] == "kanji_meaning":
            output = meanings(task)
        elif task["kind"] == "kanji_readings":
            output = {"readings": [{"char": row["char"], "on": [], "kun": []} for row in task["input"]["kanji"]]}
        elif task["kind"] == "reading_type":
            output = {"words": [{
                "ref": row["ref"], "types": [{"char": kanji["char"], "type": "훈독"} for kanji in row["kanji"]], "unsure": False,
            } for row in task["input"]["words"]]}
        elif task["kind"] == "categorize":
            output = {"assign": [{"ref": row["ref"], "categories": []} for row in task["input"]["words"]], "suggest": []}
        elif task["kind"] == "relate":
            output = {"words": [{"ref": row["ref"], "relations": [], "others": []} for row in task["input"]["words"]]}
        else:
            raise AssertionError(task["kind"])
        assert answer(client, task, output).status_code == 200, task
    session.expire_all()


def test_format_is_checked_before_anything_is_saved(session, client):
    bad = [
        [], {}, {"surface": "", "glosses": ["뜻"]}, {"surface": "〜", "glosses": ["뜻"]},
        {"surface": "〜ざるをえない!", "glosses": ["뜻"]}, {"surface": "감안", "glosses": ["뜻"]},
        {"surface": "〜しかない"}, {"surface": "〜しかない", "glosses": [" , "]}, {"surface": "〜しかない", "glosses": "뜻"},
        {"surface": "〜しかない", "glosses": ["뜻"], "reading": "shikanai"},
        {"surface": "〜しかない", "glosses": ["뜻"], "reading": "仕方"},
        {"surface": "〜しかない", "glosses": ["뜻"], "examples": [{"sentence": "", "korean": "한국어만"}]},
        {"surface": "〜しかない", "glosses": ["뜻"], "examples": [{"sentence": "한국어 문장", "korean": ""}]},
        {"surface": "〜しかない", "glosses": ["뜻"], "examples": [{"sentence": "行くしかない。", "korean": "english"}]},
        {"surface": "〜しかない", "glosses": ["뜻"], "examples": ["行くしかない。"]},
        {"surface": "〜しかない", "glosses": ["뜻"], "similar": "〜ざるを得ない"},
        {"surface": "〜しかない", "glosses": ["뜻"], "pattern": 3},
        {"surface": "〜しかない", "glosses": ["뜻"], "categories": [99]},
        {"surface": "〜しかない", "glosses": ["뜻"], "pattern": "가" * 501},
    ]
    for body in bad:
        response = post(client, body)
        assert (response.status_code, response.json()["code"]) == (400, "invalid"), body
    assert post(client, {"surface": "〜しかない", "glosses": [""]}).json()["message"] == "뜻을 적는다"
    assert post(client, {"surface": "감안", "glosses": ["뜻"]}).json()["message"] == "표제는 한자, 가나, 〜로 적는다"
    assert session.scalars(select(Word)).all() == [] and session.scalars(select(Intake)).all() == []


def test_expression_is_saved_as_a_word_and_runs_the_steps(session, client):
    category = Category(name="문형")
    session.add(category)
    session.commit()
    answered = add(client, {**EXPRESSION, "categories": [category.id]})
    word = session.scalars(select(Word)).one()
    intake = session.scalars(select(Intake)).one()
    assert answered == {"result": "queued", "items": [{
        "id": intake.id, "surface": "〜ざるを得ない", "reading": "ざるをえない", "step": intake.step,
        "step_index": intake.step and answered["items"][0]["step_index"], "status": "진행 중", "word_id": word.id,
    }]}
    # 물결과 공백을 맞춘다. 출처는 표현 입력이고 표현으로 보인다. 사전에 없어 품사는 비었다.
    assert (word.surface, word.reading, word.source, word.pos, word.needs_review) == (
        "〜ざるを得ない", "ざるをえない", "표현 입력", None, False,
    )
    assert is_expression(word)
    assert (word.pattern, word.similar) == ("동사 ない형 (する → せざる)", ["〜ないわけにはいかない", "〜しかない"])
    # 뜻은 내가 적은 것이라 쉼표로 나눠 옮겨 적은 것으로 넣는다. 뜻 쓰기는 지나간다.
    assert [(g.position, g.gloss, g.written_by) for g in session.scalars(select(WordGloss).order_by(WordGloss.position))] == [
        (1, "하지 않을 수 없다", "옮겨 적음"), (2, "해야만 한다", "옮겨 적음"),
    ]
    assert [(e.note_order, e.sentence, e.korean, e.form, e.written_by, e.reading) for e in session.scalars(
        select(Example).order_by(Example.note_order)
    )] == [
        (1, "雨なので、中止せざるを得ない。", "비가 와서 중지하지 않을 수 없다.", "ざるを得ない", "나", ""),
        (2, "上司の頼みなら、引き受けざるを得ない。", "", "ざるを得ない", "나", ""),
    ]
    assert [(link.category_id, link.assigned_by) for link in session.scalars(select(WordCategory))] == [(category.id, "나")]
    assert intake.in_dict is False and intake.categories == [category.id]
    assert "write_gloss" not in [task.kind for task in session.scalars(select(Task))]

    finish(client, session)
    assert (intake.status, word.agent_done) == ("끝남", True)
    # 표현에는 에이전트가 예문을 쓰지 않는다.
    assert [task.kind for task in session.scalars(select(Task).where(Task.status == "대기"))] == []
    done = progress(client)["recent_done"]
    assert [(row["surface"], row["glosses"], row["agent_glosses"]) for row in done] == [
        ("〜ざるを得ない", ["하지 않을 수 없다", "해야만 한다"], False),
    ]
    detail = client.get(f"/api/words/{word.id}").json()
    assert (detail["source"], detail["pattern"]) == ("표현 입력", "동사 ない형 (する → せざる)")
    assert [example["written_by"] for example in detail["examples"]] == ["나", "나"]
    assert [item["text"] for item in detail["similar"]] == ["〜ないわけにはいかない", "〜しかない"]


def test_reading_comes_from_the_dictionary_without_gaps(session, client):
    # 빈자리를 뺀 표기(勘案)로 사전을 찾는다. 읽기가 하나이면 그것을 쓰고 품사도 채운다.
    add(client, {"surface": "勘案〜", "glosses": ["감안해서 ~"]})
    word = session.scalars(select(Word)).one()
    assert (word.reading, word.pos) == ("かんあん", "명사, する동사, 타동사")
    # 읽기가 여럿이면 고르게 한다. 아무것도 저장하지 않는다.
    chosen = add(client, {"surface": "明日〜", "glosses": ["내일"]})
    assert (chosen["result"], [row["reading"] for row in chosen["candidates"]]) == (
        "choose_reading", ["あした", "あす", "みょうにち"],
    )
    # 사전에 없는 한자 표현은 읽기를 적어야 한다. 가나만인 표현은 표기에서 빈자리를 뺀 것이 읽기다.
    assert add(client, {"surface": "足を引っ張る", "glosses": ["발목을 잡다"]}) == {"result": "need_reading"}
    add(client, {"surface": "〜しかない", "glosses": ["~할 수밖에 없다"]})
    assert [(w.surface, w.reading) for w in session.scalars(select(Word).order_by(Word.id))] == [
        ("勘案〜", "かんあん"), ("〜しかない", "しかない"),
    ]
    # 사전에 표기와 읽기가 그대로 있는 표현은 품사를 채운다.
    add(client, {"surface": "勘案", "glosses": ["감안"]})
    assert session.scalars(select(Word).where(Word.surface == "勘案")).one().pos == word.pos


def test_same_surface_and_reading_is_not_made_again(session, client):
    add(client, {"surface": "〜しかない", "glosses": ["~할 수밖에 없다"]})
    for body in (
        {"surface": "~しかない", "glosses": ["다른 뜻"]},
        {"surface": "〜 しかない", "reading": "シカナイ", "glosses": ["다른 뜻"]},
    ):
        answered = add(client, body)
        assert answered["result"] == "exists"
        assert (answered["word"]["surface"], answered["word"]["glosses"]) == ("〜しかない", ["~할 수밖에 없다"])
    assert len(session.scalars(select(Word)).all()) == 1
    # 읽기를 비웠어도 표제가 같은 단어가 있으면 알린다. 사전에 없거나 사전의 읽기가 여럿이어도 같다.
    add(client, {"surface": "足を引っ張る", "reading": "あしをひっぱる", "glosses": ["발목을 잡다"]})
    add(client, {"surface": "明日〜", "reading": "あした", "glosses": ["내일"]})
    for surface in ("足を引っ張る", "明日〜"):
        answered = add(client, {"surface": surface, "glosses": ["다른 뜻"]})
        assert (answered["result"], answered["word"]["surface"]) == ("exists", surface)
    assert len(session.scalars(select(Word)).all()) == 3
    # 읽기가 다르면 다른 단어다.
    add(client, {"surface": "〜しかない", "reading": "しかないです", "glosses": ["다른 읽기"]})
    assert len(session.scalars(select(Word)).all()) == 4


def test_korean_may_contain_a_slash(session, client):
    # 칸이 나뉘어 있으니 한국어 뜻의 `/`에서 가르지 않는다.
    add(client, {"surface": "〜しかない", "glosses": ["~할 수밖에 없다"], "examples": [
        {"sentence": "行くしかない。", "korean": "A/B 중 갈 수밖에 없다."},
    ]})
    assert [(e.sentence, e.korean) for e in session.scalars(select(Example))] == [("行くしかない。", "A/B 중 갈 수밖에 없다.")]


def test_similar_links_both_ways(session, client):
    add(client, {"surface": "〜しかない", "glosses": ["~할 수밖에 없다"], "similar": ["〜ざるを得ない(딱딱함)"]})
    # 나중에 넣은 표현이 앞의 표현을 비슷한 것으로 적지 않았어도, 앞의 표현이 적어 둔 것이면 잇는다.
    add(client, {"surface": "〜ざるを得ない", "reading": "ざるをえない", "glosses": ["하지 않을 수 없다"]})
    relations = session.scalars(select(WordRelation)).all()
    assert [(r.kind, r.created_by) for r in relations] == [("유의", "나")]
    # 자기 자신은 비슷한 것에서 뺀다.
    add(client, {"surface": "〜に限る", "reading": "にかぎる", "glosses": ["~이 제일이다"], "similar": ["~に限る", "〜しかない"]})
    word = session.scalars(select(Word).where(Word.surface == "〜に限る")).one()
    assert word.similar == ["〜しかない"]
    assert len(session.scalars(select(WordRelation)).all()) == 2


def test_screen_expressions_are_expressions_everywhere(session, client, monkeypatch):
    add(client, {"surface": "〜しかない", "glosses": ["~할 수밖에 없다"]})
    add(client, {"surface": "勘案", "glosses": ["감안"]})
    add(client, {"surface": "足を引っ張る", "reading": "あしをひっぱる", "glosses": ["발목을 잡다"]})
    tomorrow = Word(surface="明日", reading="あした", source="화면 입력", agent_done=True)
    session.add_all([tomorrow, WordGloss(word=tomorrow, position=1, gloss="내일", written_by="에이전트")])
    session.commit()
    finish(client, session)
    word = session.scalars(select(Word).where(Word.surface == "〜しかない")).one()
    assert _words(session)[word.id].expression is True
    # 퀴즈는 화면에서 넣은 표현도 읽기, 표기, 한자, 빈칸, 밑줄에 내지 않고 뜻 맞히기에는 낸다.
    # 읽기의 오답은 단어가 적으면 만들지 못한다. 오답 만들기를 바꿔 끼워 어느 단어를 내는지만 본다(21의 시험과 같다).
    from yomori.api import quiz
    monkeypatch.setattr(quiz, "can_make", lambda *args: True)
    monkeypatch.setattr(quiz, "wrong_readings", lambda *args: ["あ", "い", "う"])
    book = quiz.Wordbook(session)
    every = list(book.entries.values())
    expressions = {"〜しかない", "勘案", "足を引っ張る"}
    for kind in ("reading", "surface", "kanji", "blank", "underline"):
        assert not {entry.surface for entry in quiz._maker(kind, book, every).askable} & expressions, kind
    assert {entry.surface for entry in quiz._maker("reading", book, every).askable} == {"明日"}
    assert {entry.surface for entry in quiz._maker("meaning", book, every).askable} >= expressions
    # 검색은 빈자리를 빼고도 찾는다.
    found = client.get("/api/search", params={"q": "しかない"}).json()
    assert [cell["surface"] for cell in found["words"]] == ["〜しかない"]


def test_import_keeps_screen_expressions(session, client, tmp_path, monkeypatch):
    folder = tmp_path / "notes"
    monkeypatch.setenv("YOMORI_NOTES_DIR", str(folder))
    add(client, {**EXPRESSION, "surface": "〜しかない", "reading": None, "similar": []})
    add(client, {"surface": "〜を皮切りに", "reading": "をかわきりに", "glosses": ["~을 시작으로"], "pattern": "명사"})
    finish(client, session)
    # 화면에서 넣은 표현을 어휘 노트에 적어도 표현이고 붙는 꼴과 예문이 남는다.
    write(folder, "어휘/문형.md", "〜しかない しかない ~할 수밖에 없다\n")
    run_import(session, get_settings())
    session.expire_all()
    word = session.scalars(select(Word).where(Word.surface == "〜しかない")).one()
    assert (word.source, word.pattern) == ("표현 입력", "동사 ない형 (する → せざる)")
    assert len(session.scalars(select(Example).where(Example.word_id == word.id)).all()) == 2
    # 검사는 화면에서 넣은 표현의 붙는 꼴과 예문도 본다.
    check = session.scalars(select(Task).where(Task.kind == "check_words")).one()
    row = check.input["words"][0]
    assert (row["surface"], row["pattern"], row["examples"]) == ("〜しかない", "동사 ない형 (する → せざる)", [
        "雨なので、中止せざるを得ない。 / 비가 와서 중지하지 않을 수 없다.", "上司の頼みなら、引き受けざるを得ない。",
    ])
    # 표현 노트에 적으면 표현 노트가 이어받는다. 붙는 꼴은 블록의 것이 되고, 화면에서 적은 예문 가운데
    # 블록에 없는 것은 내가 따로 만든 예문으로 남는다(노트의 예문 뒤에 보인다).
    write(folder, "표현/문형.md", PATTERNS)
    run_import(session, get_settings())
    session.expire_all()
    word = session.scalars(select(Word).where(Word.surface == "〜を皮切りに")).one()
    assert (word.source, word.pattern) == ("표현 노트", "명사")
    word = session.scalars(select(Word).where(Word.surface == "〜しかない")).one()
    assert (word.source, word.pattern) == ("표현 노트", "동사 사전형")
    assert [(e.note_order, e.sentence[:4], e.written_by) for e in session.scalars(
        select(Example).where(Example.word_id == word.id).order_by(Example.note_order.is_(None), Example.note_order, Example.id)
    )] == [(1, "終電を逃", "나"), (None, "雨なので", "나"), (None, "上司の頼", "나")]
    detail = client.get(f"/api/words/{word.id}").json()
    assert [example["sentence"][:4] for example in detail["examples"]] == ["終電を逃", "雨なので", "上司の頼"]


def test_expression_list_groups_by_my_categories(session, client):
    mine, other, agents = Category(name="문형"), Category(name="관용구"), Category(name="경제")
    session.add_all([mine, other, agents])
    session.commit()
    add(client, {"surface": "〜しかない", "glosses": ["~할 수밖에 없다"], "categories": [mine.id]})
    add(client, {"surface": "足を引っ張る", "reading": "あしをひっぱる", "glosses": ["발목을 잡다"],
                 "categories": [other.id, mine.id]})
    add(client, {"surface": "〜に限る", "reading": "にかぎる", "glosses": ["~이 제일이다"]})
    add(client, {"surface": "勘案", "glosses": ["감안"]})
    session.expire_all()
    limited = session.scalars(select(Word).where(Word.surface == "〜に限る")).one()
    # 에이전트가 부여한 카테고리로는 묶지 않는다.
    session.add(WordCategory(word=limited, category=agents, assigned_by="에이전트"))
    # 표현이 아닌 단어는 나오지 않는다.
    session.add(Word(surface="明日", reading="あした", source="화면 입력"))
    session.commit()
    listed = client.get("/api/expressions").json()
    # 칸은 표기마다 하나다.
    assert listed["total"] == 4
    assert [(group["category"] and group["category"]["name"], [cell["surface"] for cell in group["items"]])
            for group in listed["groups"]] == [
        ("관용구", ["足を引っ張る"]), ("문형", ["〜しかない", "足を引っ張る"]), (None, ["〜に限る", "勘案"]),
    ]


def test_empty_expression_list(client):
    assert client.get("/api/expressions").json() == {"total": 0, "groups": []}


def test_downgrade_keeps_screen_expressions_as_expressions(database, session):
    config, engine = database
    session.add(Word(surface="〜しかない", reading="しかない", source="표현 입력"))
    session.commit()
    command.downgrade(config, "0010")
    with engine.connect() as connection:
        assert connection.execute(text("SELECT source FROM word")).scalars().all() == ["표현 노트"]
    command.upgrade(config, "head")

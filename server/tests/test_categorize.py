import pytest
from sqlalchemy import select

from test_agent_queue import add_task, claim, client, clock  # noqa: F401
from test_import_run import notes, write  # noqa: F401
from test_worker import hermes, post, run_worker  # noqa: F401
from yomori.agent.prompts import build_prompt
from yomori.config import get_settings
from yomori.importer import categorize as importer
from yomori.importer.run import run_import
from yomori.models import Category, SuggestedCategory, Task, Word, WordCategory, WordGloss

NAMES = ["가족", "식사", "학교"]


def add_words(session, *surfaces):
    words = [Word(surface=surface, reading=surface, source="책") for surface in surfaces]
    session.add_all(words)
    session.commit()
    return words


def categorize_task(session, words, names=NAMES):
    payload = {"categories": names, "suggested": [], "words": [
        {"ref": ref, "surface": word.surface, "reading": word.reading, "glosses": [], "pos": ""}
        for ref, word in enumerate(words, 1)
    ]}
    return add_task(session, "categorize", payload=payload, target={"word": [word.id for word in words]})


def send(client, task, output, status=200, claimed=False):
    if not claimed:
        claim(client, kinds=["categorize"])
    response = client.post(f"/api/agent/tasks/{task.id}/result", json={"output": output, "tokens": 10})
    assert response.status_code == status, response.json()
    return response.json()


def links(session):
    session.expire_all()
    rows = session.execute(
        select(Word.surface, Category.name, WordCategory.assigned_by)
        .join(WordCategory, WordCategory.word_id == Word.id).join(Category)
        .order_by(Word.id, Category.name)
    )
    return [tuple(row) for row in rows]


def suggestions(session):
    session.expire_all()
    return {
        row.name: (row.status, row.examples)
        for row in session.scalars(select(SuggestedCategory).order_by(SuggestedCategory.id))
    }


@pytest.fixture
def categories(session):
    rows = {name: Category(name=name) for name in NAMES}
    session.add_all(rows.values())
    session.commit()
    return rows


def test_assign_keeps_listed_names_and_three_at_most(session, client, categories):
    session.add(Category(name="경제"))
    lesson, boil, plain = words = add_words(session, "授業料", "煮る", "それ")
    task = categorize_task(session, words, [*NAMES, "경제"])
    send(client, task, {
        "assign": [
            # 목록에 없는 이름은 버리고, 같은 이름은 한 번만, 셋까지만 받는다.
            {"ref": 1, "categories": ["학교", "없는 이름", "학교", "경제", "가족", "식사"]},
            {"ref": 2, "categories": ["식사"]},
            {"ref": 3, "categories": []},
        ],
        "suggest": [],
    })
    assert links(session) == [
        ("授業料", "가족", "에이전트"), ("授業料", "경제", "에이전트"), ("授業料", "학교", "에이전트"),
        ("煮る", "식사", "에이전트"),
    ]
    assert task.status == "끝남" and all(word.agent_done for word in words)
    assert suggestions(session) == {}


def test_agent_never_removes_what_i_assigned(session, client, categories):
    word, = add_words(session, "煮る")
    session.add_all([
        WordCategory(word=word, category=categories["가족"], assigned_by="나"),
        WordCategory(word=word, category=categories["학교"], assigned_by="에이전트"),
        WordCategory(word=word, category=categories["식사"], assigned_by="에이전트", edited=True),
    ])
    session.commit()
    send(client, categorize_task(session, [word]), {"assign": [{"ref": 1, "categories": ["가족"]}], "suggest": []})
    # 전에 에이전트가 붙인 것만 이번 답으로 바뀐다. 내가 붙인 것과 내가 고친 것은 남는다.
    assert links(session) == [("煮る", "가족", "나"), ("煮る", "식사", "에이전트")]


def test_suggestions_pile_up_and_rejected_names_stay_out(session, client, categories):
    boil, fry, ride, stew = words = add_words(session, "煮る", "焼く", "乗車", "煮込む")
    session.add(SuggestedCategory(name="교통", examples=[{"word": 999, "surface": "発車"}], status="버림"))
    session.commit()
    first = categorize_task(session, [boil, ride, fry])
    send(client, first, {
        "assign": [{"ref": 1, "categories": ["식사"]}, {"ref": 2, "categories": []}, {"ref": 3, "categories": []}],
        # 단어 하나만을 위한 새 이름은 받지 않는다. 같은 ref를 두 번 적어도 한 단어다.
        "suggest": [
            {"name": " 요리 ", "refs": [1, 3, 1]}, {"name": "교통", "refs": [2, 3]}, {"name": "빈 것", "refs": []},
            {"name": "불", "refs": [3, 3]},
        ],
    })
    assert suggestions(session) == {
        "교통": ("버림", [{"word": 999, "surface": "発車"}]),
        "요리": ("대기", [{"word": boil.id, "surface": "煮る"}, {"word": fry.id, "surface": "焼く"}]),
    }
    # 같은 이름의 추천이 기다리고 있으면 근거가 된 단어만 더한다. 이때는 단어가 하나여도 받는다.
    second = categorize_task(session, [stew, boil])
    send(client, second, {
        "assign": [{"ref": 1, "categories": []}, {"ref": 2, "categories": ["식사"]}],
        "suggest": [{"name": "요리", "refs": [1]}],
    })
    assert suggestions(session)["요리"] == ("대기", [
        {"word": boil.id, "surface": "煮る"}, {"word": fry.id, "surface": "焼く"}, {"word": stew.id, "surface": "煮込む"},
    ])
    assert links(session) == [("煮る", "식사", "에이전트")]


def test_claim_carries_the_lists_of_that_moment(session, client, categories):
    # 묶음은 한꺼번에 올라간다. 앞의 묶음이 추천한 이름과 그 사이에 더한 카테고리를 뒤의 묶음이 알도록 내줄 때 싣는다.
    boil, fry, ride = add_words(session, "煮る", "焼く", "乗車")
    first, second = categorize_task(session, [boil, fry]), categorize_task(session, [ride])
    assert claim(client, kinds=["categorize"])["task"]["input"]["suggested"] == []
    client.post(f"/api/agent/tasks/{first.id}/result", json={"tokens": 10, "output": {
        "assign": [{"ref": 1, "categories": []}, {"ref": 2, "categories": []}],
        "suggest": [{"name": "요리", "refs": [1, 2]}, {"name": "불", "refs": [1, 2]}],
    }})
    session.add_all([
        Category(name="교통"), SuggestedCategory(name="버린 것", examples=[], status="버림"),
    ])
    session.commit()
    got = claim(client, kinds=["categorize"])["task"]
    assert (got["id"], got["input"]["categories"], got["input"]["suggested"]) == (second.id, ["가족", "교통", "식사", "학교"], ["요리", "불"])
    session.expire_all()
    assert list(second.input) == ["categories", "suggested", "words"] and second.input == got["input"]
    assert "앞서 추천되어 기다리고 있는 이름" in build_prompt("categorize", got["input"])
    # 내줄 때 목록에 있던 이름은 붙일 수 있다.
    client.post(f"/api/agent/tasks/{second.id}/result", json={"tokens": 10, "output": {
        "assign": [{"ref": 1, "categories": ["교통"]}], "suggest": [{"name": "요리", "refs": [1]}],
    }})
    assert links(session) == [("乗車", "교통", "에이전트")]
    assert [example["surface"] for example in suggestions(session)["요리"][1]] == ["煮る", "焼く", "乗車"]
    # 근거가 셋이 된 추천만 목록에 보인다.
    assert [row["name"] for row in client.get("/api/categories").json()["suggestions"]] == ["요리"]


def test_waiting_suggestion_named_in_assign_counts_as_evidence(session, client, categories):
    # 기다리는 추천의 이름을 assign에 적는 일이 있다. 카테고리가 아니라 붙이지 못하지만 그 추천의 근거로 센다.
    boil, fry, ride = add_words(session, "煮る", "焼く", "乗車")
    session.add_all([
        SuggestedCategory(name="요리", examples=[{"word": boil.id, "surface": "煮る"}], status="대기"),
        SuggestedCategory(name="교통", examples=[], status="버림"),
    ])
    session.commit()
    send(client, categorize_task(session, [boil, fry, ride]), {
        "assign": [
            {"ref": 1, "categories": ["요리", "식사"]}, {"ref": 2, "categories": [" 요리 ", "없는 이름"]},
            {"ref": 3, "categories": ["교통"]},
        ],
        "suggest": [],
    })
    assert links(session) == [("煮る", "식사", "에이전트")]
    assert suggestions(session) == {
        "요리": ("대기", [{"word": boil.id, "surface": "煮る"}, {"word": fry.id, "surface": "焼く"}]),
        "교통": ("버림", []),
    }
    # 이 답이 새로 추천한 이름을 assign에도 적었으면 그 단어도 근거에 든다.
    stew, grill, steam = add_words(session, "煮込む", "炙る", "蒸す")
    send(client, categorize_task(session, [stew, grill, steam]), {
        "assign": [{"ref": 1, "categories": []}, {"ref": 2, "categories": []}, {"ref": 3, "categories": ["불"]}],
        "suggest": [{"name": "불", "refs": [1, 2]}],
    })
    assert [example["surface"] for example in suggestions(session)["불"][1]] == ["煮込む", "炙る", "蒸す"]


def test_suggesting_an_existing_category_assigns_it(session, client, categories):
    # 작업을 올린 뒤에 같은 이름의 추천을 추가했다. 뒤에 온 답의 추천은 쌓지 않고 붙인다.
    boil, = add_words(session, "煮る")
    task = categorize_task(session, [boil])
    claim(client, kinds=["categorize"])
    session.add_all([Category(name="요리"), SuggestedCategory(name="요리", examples=[], status="추가함")])
    session.commit()
    send(client, task, {"assign": [{"ref": 1, "categories": ["식사"]}], "suggest": [{"name": "요리", "refs": [1]}]}, claimed=True)
    assert links(session) == [("煮る", "식사", "에이전트"), ("煮る", "요리", "에이전트")]
    assert suggestions(session) == {"요리": ("추가함", [])}


def test_suggested_existing_names_stay_within_three_and_listed_names_are_dropped(session, client, categories):
    boil, fry = words = add_words(session, "煮る", "焼く")
    task = categorize_task(session, words)
    claim(client, kinds=["categorize"])
    session.add(Category(name="요리"))
    session.commit()
    send(client, task, {
        "assign": [{"ref": 1, "categories": ["가족", "식사", "학교"]}, {"ref": 2, "categories": []}],
        # 요리는 작업을 받아 간 뒤에 생겼다. 식사는 입력의 목록에 있던 이름이라 추천에 적어도 붙이지 않는다.
        "suggest": [{"name": "요리", "refs": [1, 2]}, {"name": "식사", "refs": [2]}],
    }, claimed=True)
    assert links(session) == [
        ("煮る", "가족", "에이전트"), ("煮る", "식사", "에이전트"), ("煮る", "학교", "에이전트"),
        ("焼く", "요리", "에이전트"),
    ]
    assert suggestions(session) == {}


@pytest.mark.parametrize(("output", "said"), [
    ({"assign": []}, "키가"),
    ({"assign": [{"ref": 1, "categories": []}], "suggest": []}, "입력의 단어가 모두 있지 않다"),
    ({"assign": [{"ref": 1, "categories": []}, {"ref": 1, "categories": []}], "suggest": []}, "두 번 나온다"),
    ({"assign": [{"ref": 1, "categories": []}, {"ref": 3, "categories": []}], "suggest": []}, "ref가 입력에 없다"),
    ({"assign": [{"ref": 1, "categories": "식사"}, {"ref": 2, "categories": []}], "suggest": []}, "배열이 아니다"),
    ({"assign": [{"ref": 1, "categories": [["식사"]]}, {"ref": 2, "categories": []}], "suggest": []}, "글이 아닌 것"),
    ({"assign": [{"ref": 1, "categories": [], "unsure": False}, {"ref": 2, "categories": []}], "suggest": []}, "키가"),
    ({"assign": [{"ref": 1, "categories": []}, {"ref": 2, "categories": []}],
      "suggest": [{"name": " ", "refs": [1]}]}, "name이 비어 있다"),
    ({"assign": [{"ref": 1, "categories": []}, {"ref": 2, "categories": []}],
      "suggest": [{"name": "요리", "refs": [3]}]}, "입력에 없는 ref"),
])
def test_wrong_shapes_go_back_to_the_queue(session, client, categories, output, said):
    task = categorize_task(session, add_words(session, "煮る", "焼く"))
    assert said in send(client, task, output, status=400)["message"]
    session.expire_all()
    assert (task.status, task.attempts) == ("대기", 1)
    assert links(session) == [] and suggestions(session) == {}


def test_deleted_word_is_skipped(session, client, categories):
    boil, fry = add_words(session, "煮る", "焼く")
    task = categorize_task(session, [boil, fry])
    session.delete(boil)
    session.commit()
    send(client, task, {
        "assign": [{"ref": 1, "categories": ["식사"]}, {"ref": 2, "categories": ["식사"]}],
        "suggest": [{"name": "요리", "refs": [1]}],
    })
    assert links(session) == [("焼く", "식사", "에이전트")]
    assert suggestions(session) == {}


def test_worker_runs_a_categorize_task(session, client, post, hermes, categories):
    boil, fry = words = add_words(session, "煮る", "焼く")
    task = categorize_task(session, words)
    assert '"categories":["가족","식사","학교"]' in build_prompt("categorize", task.input)
    done, lines = run_worker(post, hermes)
    assert done == 1 and "categorize" in lines[0] and "끝남" in lines[0]
    assert links(session) == [("煮る", "가족", "에이전트"), ("焼く", "가족", "에이전트")]
    assert suggestions(session) == {"새 주제": ("대기", [
        {"word": boil.id, "surface": "煮る"}, {"word": fry.id, "surface": "焼く"},
    ])}


# 넣기

def pending(session):
    session.expire_all()
    return list(session.scalars(select(Task).where(Task.kind == "categorize", Task.status == "대기").order_by(Task.id)))


def surfaces(task):
    return [(row["ref"], row["surface"]) for row in task.input["words"]]


def test_import_queues_batches_and_not_again(session, notes, monkeypatch):
    monkeypatch.setattr(importer, "CATEGORIZE_BATCH", 2)
    write(notes, "_분류.md", "학교\n가족\n")
    write(notes, "0001.md", "## 明 밝을 명\n0001\n### 음독\n明暗 めいあん 명암\n説明 せつめい 설명, 해설\n### 훈독\n明かり あかり 불빛\n")
    first = run_import(session, get_settings())
    one, two = pending(session)
    words = {word.surface: word for word in session.scalars(select(Word))}
    # 목록은 이름의 순서이고, 단어는 노트의 순서로 묶는다. 뜻과 품사가 함께 간다.
    assert one.input == {"categories": ["가족", "학교"], "suggested": [], "words": [
        {"ref": 1, "surface": "明暗", "reading": "めいあん", "glosses": ["명암"], "pos": ""},
        {"ref": 2, "surface": "説明", "reading": "せつめい", "glosses": ["설명", "해설"], "pos": ""},
    ]}
    assert one.target == {"word": [words["明暗"].id, words["説明"].id]} and one.run_id == first.id
    assert surfaces(two) == [(1, "明かり")] and two.origin == "넣기"
    assert first.report["tasks"]["categorize"] == 2 and first.finished_at is None
    assert not any(word.agent_done for word in words.values())

    # 같은 폴더로 다시 넣으면 새로 생기지 않는다. 끝난 작업의 단어도 다시 올리지 않는다.
    one.status = "끝남"
    session.commit()
    again = run_import(session, get_settings())
    assert again.report["tasks"]["categorize"] == 0 and again.finished_at is not None
    assert pending(session) == [two]


def test_changed_word_moves_to_a_new_batch(session, notes):
    write(notes, "_분류.md", "학교\n")
    write(notes, "0001.md", "## 明 밝을 명\n0001\n### 음독\n明暗 めいあん 명암\n説明 せつめい 설명\n")
    first = run_import(session, get_settings())
    old, = pending(session)

    write(notes, "_분류.md", "학교\n가족\n")
    write(notes, "0001.md", "## 明 밝을 명\n0001\n### 음독\n明暗 めいあん 명암\n説明 せつめい 해설\n照明 しょうめい 조명\n")
    second = run_import(session, get_settings())
    kept, new = pending(session)
    # 바뀐 단어는 대기 중인 묶음에서 빠져 새 단어와 함께 새 묶음에 든다. 목록은 지금의 것으로 맞춘다.
    assert kept.id == old.id and surfaces(kept) == [(1, "明暗")] and kept.run_id == first.id
    assert kept.input["categories"] == ["가족", "학교"]
    assert surfaces(new) == [(1, "説明"), (2, "照明")] and new.run_id == second.id
    assert new.input["words"][0]["glosses"] == ["해설"]
    assert first.finished_at is None

    # 묶음의 단어가 모두 바뀌면 그 작업을 지우고, 남은 작업이 없는 실행 기록을 닫는다.
    write(notes, "0001.md", "## 明 밝을 명\n0001\n### 음독\n明暗 めいあん 밝음과 어두움\n説明 せつめい 해설\n照明 しょうめい 조명\n")
    for task in session.scalars(select(Task).where(Task.kind != "categorize")):
        session.delete(task)
    session.commit()
    third = run_import(session, get_settings())
    assert session.get(Task, old.id) is None and first.finished_at is not None
    assert [surfaces(task) for task in pending(session)] == [[(1, "説明"), (2, "照明")], [(1, "明暗")]]
    assert pending(session)[1].run_id == third.id


def test_changed_word_is_queued_again_after_its_task_finished(session, notes, client, categories):
    write(notes, "0001.md", "## 煮 삶을 자\n0001\n### 훈독\n煮る にる 삶다\n")
    run_import(session, get_settings())
    task, = pending(session)
    word = session.scalar(select(Word))
    session.add(WordCategory(word=word, category=categories["가족"], assigned_by="나"))
    session.commit()
    send(client, task, {"assign": [{"ref": 1, "categories": ["식사", "학교"]}], "suggest": []})
    assert pending(session) == []

    write(notes, "0001.md", "## 煮 삶을 자\n0001\n### 훈독\n煮る にる 조리다\n")
    run_import(session, get_settings())
    again, = pending(session)
    assert again.input["words"][0]["glosses"] == ["조리다"]
    send(client, again, {"assign": [{"ref": 1, "categories": ["식사"]}], "suggest": []})
    assert links(session) == [("煮る", "가족", "나"), ("煮る", "식사", "에이전트")]


def test_words_never_categorized_are_queued_once_categories_exist(session, notes):
    # 고를 카테고리가 없으면 올리지 않는다. 카테고리가 생긴 뒤의 넣기에서, 바뀌지 않은 단어도 올라간다.
    write(notes, "0001.md", "## 明 밝을 명\n0001\n### 음독\n明暗 めいあん 명암\n")
    first = run_import(session, get_settings())
    assert pending(session) == [] and first.report["tasks"]["categorize"] == 0
    for task in session.scalars(select(Task)):
        task.status = "끝남"
    word = session.scalar(select(Word))
    word.agent_done = True
    session.add(Word(surface="화면", reading="화면", source="화면 입력"))
    session.commit()

    write(notes, "_분류.md", "학교\n")
    second = run_import(session, get_settings())
    task, = pending(session)
    # 노트에 없는 단어(화면에서 넣은 것)는 올리지 않는다.
    assert surfaces(task) == [(1, "明暗")] and task.run_id == second.id
    assert second.report["counts"]["word"] == {"created": 0, "updated": 0, "skipped": 1}
    assert not word.agent_done and second.finished_at is None
    assert [line.gloss for line in session.scalars(select(WordGloss))] == ["명암"]


def test_tasks_in_progress_or_failed_are_left_alone(session, notes):
    write(notes, "_분류.md", "학교\n")
    write(notes, "0001.md", "## 明 밝을 명\n0001\n### 음독\n明暗 めいあん 명암\n説明 せつめい 설명\n")
    run_import(session, get_settings())
    claimed, = pending(session)
    claimed.status = "진행 중"
    session.commit()
    # 받아 간 묶음은 건드리지 않는다. 바뀐 단어는 새 묶음으로 따로 올라간다.
    write(notes, "0001.md", "## 明 밝을 명\n0001\n### 음독\n明暗 めいあん 명암\n説明 せつめい 해설\n")
    run_import(session, get_settings())
    new, = pending(session)
    assert surfaces(claimed) == [(1, "明暗"), (2, "説明")] and claimed.input["words"][1]["glosses"] == ["설명"]
    assert surfaces(new) == [(1, "説明")] and new.input["words"][0]["glosses"] == ["해설"]

    # 실패로 굳은 묶음의 단어는 바뀌기 전에는 다시 올리지 않는다.
    claimed.status = new.status = "실패"
    session.commit()
    again = run_import(session, get_settings())
    assert pending(session) == [] and again.report["tasks"]["categorize"] == 0

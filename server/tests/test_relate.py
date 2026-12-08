import pytest
from sqlalchemy import delete, select

from test_agent_queue import add_task, claim, client, clock  # noqa: F401
from test_import_run import notes, write  # noqa: F401
from test_worker import hermes, post, run_worker  # noqa: F401
from yomori import worker
from yomori.agent import kinds
from yomori.agent.prompts import reasoning
from yomori.config import get_settings
from yomori.importer import relate
from yomori.importer.run import run_import
from yomori.models import Category, Kanji, Run, Task, Word, WordCategory, WordGloss, WordKanji, WordRelation


def add_word(session, surface, reading, *glosses, pos="명사", kanji=(), categories=()):
    word = Word(surface=surface, reading=reading, source="책", pos=pos, agent_done=True)
    session.add(word)
    session.add_all(
        WordGloss(word=word, position=position, gloss=gloss, written_by="옮겨 적음")
        for position, gloss in enumerate(glosses, 1)
    )
    session.add_all(WordKanji(word=word, kanji=item, position=position) for position, item in enumerate(kanji, 1))
    session.add_all(WordCategory(word=word, category=item, assigned_by="나") for item in categories)
    session.flush()
    return word


def candidates(session, word, queued=(), **options):
    vocabulary = relate.load_vocabulary(session)
    return [
        (vocabulary.words[other].surface, why)
        for other, why in relate.find_candidates(vocabulary, word.id, set(queued), **options)
    ]


def relate_tasks(session, *statuses):
    return list(session.scalars(
        select(Task).where(Task.kind == "relate", Task.status.in_(statuses or ("대기",))).order_by(Task.id)
    ))


def relate_task(session, rows):
    """rows는 (단어, 후보들)이다. 넣기가 올린 것과 같은 모양의 작업을 만든다."""
    vocabulary = relate.load_vocabulary(session)
    payload = {"words": relate.number_words([
        relate.relate_row(vocabulary, word.id, [(other.id, "한자") for other in others]) for word, others in rows
    ])}
    return add_task(session, "relate", payload=payload, target={"word": [word.id for word, _ in rows]})


def answer(ref, relations=(), others=()):
    return {
        "ref": ref,
        "relations": [{"id": other.id, "kind": kind, "note": note} for other, kind, note in relations],
        "others": [{"surface": surface, "reading": reading, "kind": kind} for surface, reading, kind in others],
    }


def send(client, task, *answers, tokens=100):
    assert claim(client, kinds=["relate"])["task"]["id"] == task.id
    return client.post(f"/api/agent/tasks/{task.id}/result", json={"output": {"words": list(answers)}, "tokens": tokens})


def relations(session):
    session.expire_all()
    return [
        (row.word_a.surface, row.word_b.surface, row.kind, row.note, row.created_by)
        for row in session.scalars(select(WordRelation).order_by(WordRelation.id))
    ]


# 후보 모으기

def test_candidates_come_in_order_of_gloss_category_kanji(session):
    said, bright = Kanji(char="説", status="등록"), Kanji(char="明", status="등록")
    school = Category(name="학교")
    session.add_all([said, bright, school])
    by_kanji = add_word(session, "解説", "かいせつ", "해설", kanji=[said])
    by_category = add_word(session, "授業", "じゅぎょう", "수업", categories=[school])
    by_gloss = add_word(session, "釈明", "しゃくめい", "해명")
    unrelated = add_word(session, "机", "つくえ", "책상")
    # 여러 까닭에 드는 단어는 앞의 까닭으로 한 번만 든다. 괄호만 다른 뜻은 맞춤 꼴이 같다.
    every = add_word(session, "説く", "とく", "설명(하다)", pos="동사, 타동사", kanji=[said], categories=[school])
    word = add_word(session, "説明", "せつめい", "설명", "해명", kanji=[said, bright], categories=[school])

    assert candidates(session, word) == [
        ("釈明", "뜻"), ("説く", "뜻"), ("授業", "카테고리"), ("解説", "한자"),
    ]
    assert candidates(session, word, limit=2) == [("釈明", "뜻"), ("説く", "뜻")]
    assert candidates(session, unrelated) == []
    assert max(by_kanji.id, by_category.id, by_gloss.id, every.id) < word.id


def test_kanji_only_candidates_need_the_same_pos(session):
    said = Kanji(char="説", status="등록")
    session.add(said)
    noun = add_word(session, "解説", "かいせつ", "해설", pos="명사, する동사, 타동사", kanji=[said])
    add_word(session, "説く", "とく", "설득하다", pos="동사, 타동사", kanji=[said])
    add_word(session, "説法", "せっぽう", "설법", pos=None, kanji=[said])
    same_gloss_verb = add_word(session, "説き明かす", "ときあかす", "설명", pos="동사, 타동사", kanji=[said])
    word = add_word(session, "説明", "せつめい", "설명", pos="명사, する동사, 타동사", kanji=[said])
    # する동사, 타동사, 자동사만 같아서는 같은 품사가 아니다. 품사가 빈 단어는 같은 한자만으로는 들지 않는다.
    assert candidates(session, word) == [("説き明かす", "뜻"), ("解説", "한자")]
    assert relate.main_pos("명사, する동사, 타동사") == {"명사"} and relate.main_pos(None) == set()
    assert max(noun.id, same_gloss_verb.id) < word.id


def test_kanji_candidates_prefer_more_shared_kanji_then_same_pos_text(session):
    one, two = Kanji(char="工", status="등록"), Kanji(char="作", status="등록")
    session.add_all([one, two])
    add_word(session, "工場", "こうじょう", "공장", kanji=[one])
    add_word(session, "加工", "かこう", "가공", pos="명사, する동사, 타동사", kanji=[one])
    add_word(session, "作工", "さっこう", "작공", kanji=[two, one])
    word = add_word(session, "工作", "こうさく", "공작", pos="명사, する동사, 타동사", kanji=[one, two])
    assert candidates(session, word) == [("作工", "한자"), ("加工", "한자"), ("工場", "한자")]
    assert candidates(session, word, limit=1) == [("作工", "한자")]


def test_pair_is_seen_once(session):
    letter = Kanji(char="口", status="등록")
    session.add(letter)
    old = add_word(session, "人口", "じんこう", "인구", kanji=[letter])
    entrance = add_word(session, "入口", "いりぐち", "입구", kanji=[letter])
    exit_ = add_word(session, "出口", "でぐち", "출구", kanji=[letter])
    both = {entrance.id, exit_.id}
    # 함께 올리는 단어끼리는 뒤에 들어온 쪽의 후보에만 앞의 단어가 든다. 이미 있던 단어는 양쪽에 든다.
    assert candidates(session, entrance, both) == [("人口", "한자")]
    assert candidates(session, exit_, both) == [("人口", "한자"), ("入口", "한자")]
    # 혼자 올리면(바뀐 단어) 뒤의 단어도 후보다.
    assert candidates(session, entrance, {entrance.id}) == [("人口", "한자"), ("出口", "한자")]

    # 이미 이어진 짝과 다른 작업이 보고 있는 짝은 넣지 않는다.
    session.add(WordRelation(word_a_id=exit_.id, word_b_id=entrance.id, kind="반의", created_by="나"))
    relate_task(session, [(old, [exit_])])
    assert candidates(session, exit_, {exit_.id}) == []
    assert candidates(session, entrance, {entrance.id}) == [("人口", "한자")]


def test_batches_skip_words_without_candidates(session):
    letter = Kanji(char="口", status="등록")
    session.add(letter)
    words = [add_word(session, f"口{index}", f"くち{index}", f"입{index}", kanji=[letter]) for index in range(5)]
    alone = add_word(session, "机", "つくえ", "책상")
    vocabulary = relate.load_vocabulary(session)
    batches = relate.relate_batches(vocabulary, [word.id for word in [*words, alone]], limit=2, size=3)
    # 첫 단어는 앞의 단어가 없어 후보가 없다.
    assert [ids for ids, _ in batches] == [[word.id for word in words[1:4]], [words[4].id]]
    rows = batches[0][1]["words"]
    assert [row["ref"] for row in rows] == [1, 2, 3]
    assert rows[2] == {
        "ref": 3, "surface": "口3", "reading": "くち3", "glosses": ["입3"], "pos": "명사",
        "candidates": [
            {"id": words[0].id, "surface": "口0", "reading": "くち0", "glosses": ["입0"], "why": "한자"},
            {"id": words[1].id, "surface": "口1", "reading": "くち1", "glosses": ["입1"], "why": "한자"},
        ],
    }
    measured = relate.measure(session, 2, 3)
    assert (measured["words"], measured["queued_words"], measured["candidates"], measured["tasks"]) == (6, 4, 7, 2)
    assert measured["by_why"] == {"한자": 7} and measured["tokens"] > 0


# 넣기

# 예시 사전에 있는 단어를 쓴다. 사전에 없으면 품사가 비어 같은 한자만으로는 후보가 되지 않는다.
CARD = "## 半 반 반\n0001\n### 음독\n半片 はんぺん 한펜\n半月 はんげつ 반달\n{more}### 음\nはん\n"
THIRD = "半月 はんつき 반개월\n"


def word_ids(session):
    return dict(session.execute(select(Word.reading, Word.id)).all())


def test_import_queues_relate_and_reimport_adds_nothing(session, notes):
    write(notes, "0001.md", CARD.format(more=""))
    write(notes, "0002.md", "## 机 책상 궤\n0002\n### 훈독\n机 つくえ 책상\n")
    first = run_import(session, get_settings())
    task, = relate_tasks(session)
    ids = word_ids(session)
    assert first.report["tasks"]["relate"] == 1 and task.run_id == first.id and task.origin == "넣기"
    # 뒤에 들어온 단어의 후보에만 앞의 단어가 든다. 후보가 없는 단어는 올리지 않는다.
    assert task.target == {"word": [ids["はんげつ"]]}
    assert task.input == {"words": [{
        "ref": 1, "surface": "半月", "reading": "はんげつ", "glosses": ["반달"], "pos": "명사",
        "candidates": [{"id": ids["はんぺん"], "surface": "半片", "reading": "はんぺん", "glosses": ["한펜"], "why": "한자"}],
    }]}
    assert not session.get(Word, ids["はんげつ"]).agent_done

    # 같은 폴더로 다시 넣으면 새로 생기지 않는다.
    again = run_import(session, get_settings())
    assert again.report["tasks"]["relate"] == 0 and relate_tasks(session) == [task]

    # 단어 하나를 더하면 그 단어의 작업만 생기고 앞의 단어가 후보에 든다.
    write(notes, "0001.md", CARD.format(more=THIRD))
    third = run_import(session, get_settings())
    old, new = relate_tasks(session)
    assert old is task and third.report["tasks"]["relate"] == 1
    assert new.target == {"word": [word_ids(session)["はんつき"]]} and new.run_id == third.id
    # 한자가 둘 겹치는 단어가 먼저다.
    assert [c["reading"] for c in new.input["words"][0]["candidates"]] == ["はんげつ", "はんぺん"]


def test_changed_word_moves_to_a_new_relate_task(session, notes):
    write(notes, "0001.md", CARD.format(more=THIRD))
    first = run_import(session, get_settings())
    ids = word_ids(session)
    task, = relate_tasks(session)
    assert task.target == {"word": [ids["はんげつ"], ids["はんつき"]]}

    # 묶음의 단어가 모두 바뀌면 그 작업은 지워지고 새 묶음이 올라간다. 바뀐 단어끼리는 뒤의 단어 쪽에서 본다.
    write(notes, "0001.md", CARD.format(more=THIRD).replace("반달", "반월").replace("반개월", "보름"))
    second = run_import(session, get_settings())
    task, = relate_tasks(session)
    assert task.run_id == second.id != first.id and task.target == {"word": [ids["はんげつ"], ids["はんつき"]]}
    assert task.input["words"][0]["glosses"] == ["반월"]
    assert [(c["reading"], c["glosses"]) for c in task.input["words"][1]["candidates"]] == [
        ("はんげつ", ["반월"]), ("はんぺん", ["한펜"]),
    ]

    # 하나만 바뀌면 그 단어만 묶음에서 빠진다. 다른 단어의 후보로 든 곳에서는 뜻만 새로 적는다.
    write(notes, "0001.md", CARD.format(more=THIRD).replace("반개월", "보름"))
    third = run_import(session, get_settings())
    old, new = relate_tasks(session)
    assert (old.run_id, old.target) == (second.id, {"word": [ids["はんつき"]]})
    assert [(row["ref"], row["reading"]) for row in old.input["words"]] == [(1, "はんつき")]
    assert [(c["reading"], c["glosses"]) for c in old.input["words"][0]["candidates"]] == [
        ("はんげつ", ["반달"]), ("はんぺん", ["한펜"]),
    ]
    # はんつき와의 짝은 대기 중인 작업이 보고 있으므로 새 작업에 다시 넣지 않는다.
    assert (new.run_id, new.target) == (third.id, {"word": [ids["はんげつ"]]})
    assert [c["reading"] for c in new.input["words"][0]["candidates"]] == ["はんぺん"]
    assert not session.get(Word, ids["はんげつ"]).agent_done and not session.get(Word, ids["はんつき"]).agent_done


def test_pruning_the_last_relate_closes_its_run(session, notes):
    write(notes, "0001.md", CARD.format(more=""))
    first = run_import(session, get_settings())
    for task in session.scalars(select(Task).where(Task.kind != "relate")):
        task.status = "끝남"
    session.commit()
    assert first.finished_at is None and len(relate_tasks(session)) == 1

    write(notes, "0001.md", CARD.format(more="").replace("반달", "반월"))
    second = run_import(session, get_settings())
    task, = relate_tasks(session)
    assert task.run_id == second.id and first.finished_at is not None and second.finished_at is None


def test_claimed_relate_is_left_alone(session, notes):
    write(notes, "0001.md", CARD.format(more=""))
    run_import(session, get_settings())
    task, = relate_tasks(session)
    task.status = "진행 중"
    before = task.input
    session.commit()

    write(notes, "0001.md", CARD.format(more="").replace("반달", "반월"))
    second = run_import(session, get_settings())
    session.expire_all()
    # 받아 간 작업은 그대로다. 그 작업이 보고 있는 짝은 새로 올리지 않는다.
    assert (task.status, task.input) == ("진행 중", before)
    assert second.report["tasks"]["relate"] == 0 and relate_tasks(session) == []


def test_related_pairs_are_not_queued_again(session, notes):
    write(notes, "0001.md", CARD.format(more=""))
    run_import(session, get_settings())
    task, = relate_tasks(session)
    ids = word_ids(session)
    session.delete(task)
    session.add(WordRelation(word_a_id=ids["はんぺん"], word_b_id=ids["はんげつ"], kind="유의", created_by="에이전트"))
    session.commit()
    write(notes, "0001.md", CARD.format(more="").replace("반달", "반월"))
    assert run_import(session, get_settings()).report["tasks"]["relate"] == 0


def test_words_never_related_are_queued_once(session, notes):
    # 이 단계가 생기기 전에 넣은 단어장이다. 단어는 그대로인데 relate의 대상이 된 적이 없다.
    write(notes, "0001.md", CARD.format(more=THIRD))
    write(notes, "0002.md", "## 机 책상 궤\n0002\n### 훈독\n机 つくえ 책상\n")
    run_import(session, get_settings())
    session.execute(delete(Task))
    for word in session.scalars(select(Word)):
        word.agent_done = True
    session.commit()
    ids = word_ids(session)

    again = run_import(session, get_settings())
    task, = relate_tasks(session)
    # 바뀐 단어가 없어도 올라간다. 처음 넣을 때와 같이 자기보다 먼저 들어온 단어만 후보다.
    assert again.report["tasks"]["relate"] == 1 and again.finished_at is None and task.run_id == again.id
    assert task.target == {"word": [ids["はんげつ"], ids["はんつき"]]}
    assert [[c["reading"] for c in row["candidates"]] for row in task.input["words"]] == [
        ["はんぺん"], ["はんげつ", "はんぺん"],
    ]
    assert not session.get(Word, ids["はんつき"]).agent_done and session.get(Word, ids["はんぺん"]).agent_done

    # 한 번 더 넣으면 새로 생기지 않는다. 후보가 없던 단어를 다시 보아도 후보가 없다.
    third = run_import(session, get_settings())
    assert third.report["tasks"]["relate"] == 0 and third.finished_at is not None and relate_tasks(session) == [task]
    # 작업이 끝나 그 짝이 이어지지 않은 채여도, 먼저 들어온 단어의 후보에 뒤의 단어를 넣어 다시 보지 않는다.
    task.status = "끝남"
    session.commit()
    assert run_import(session, get_settings()).report["tasks"]["relate"] == 0
    vocabulary = relate.load_vocabulary(session)
    assert relate.relate_batches(vocabulary, [ids["はんぺん"]], earlier_only={ids["はんぺん"]}) == []
    assert relate.relate_batches(vocabulary, [ids["はんぺん"]]) != []


def test_changed_word_that_was_never_related_still_sees_later_words(session, notes):
    # 먼저 들어온 단어는 대상이 된 적이 없고, 뒤의 단어는 이미 대상이 된 적이 있다(작업이 끝났고 잇지 않았다).
    write(notes, "0001.md", CARD.format(more=""))
    run_import(session, get_settings())
    task, = relate_tasks(session)
    task.status = "끝남"
    session.commit()
    ids = word_ids(session)
    # 먼저 들어온 단어의 뜻을 고쳤다. 바뀐 단어는 뒤에 들어온 단어도 후보로 다시 본다.
    write(notes, "0001.md", CARD.format(more="").replace("한펜", "어묵"))
    again = run_import(session, get_settings())
    new, = relate_tasks(session)
    assert again.report["tasks"]["relate"] == 1 and new.target == {"word": [ids["はんぺん"]]}
    assert [c["reading"] for c in new.input["words"][0]["candidates"]] == ["はんげつ"]


def test_late_and_changed_words_see_each_pair_once(session, notes):
    write(notes, "0001.md", CARD.format(more=THIRD))
    run_import(session, get_settings())
    session.execute(delete(Task))
    session.commit()
    ids = word_ids(session)
    # 가운데 단어의 뜻만 고쳤다. 바뀐 단어와 뒤늦게 올리는 단어가 함께 올라가도 짝은 한 번만 든다.
    write(notes, "0001.md", CARD.format(more=THIRD).replace("반달", "반월"))
    run_import(session, get_settings())
    task, = relate_tasks(session)
    assert task.target == {"word": [ids["はんげつ"], ids["はんつき"]]}
    pairs = [
        relate.pair(word_id, candidate["id"])
        for word_id, row in zip(task.target["word"], task.input["words"]) for candidate in row["candidates"]
    ]
    assert sorted(pairs) == sorted(set(pairs)) and len(pairs) == 3


# 모양 검사

def relate_input(session):
    letter = Kanji(char="口", status="등록")
    session.add(letter)
    old = add_word(session, "人口", "じんこう", "인구", kanji=[letter])
    entrance = add_word(session, "入口", "いりぐち", "입구", kanji=[letter])
    exit_ = add_word(session, "出口", "でぐち", "출구", kanji=[letter])
    task = relate_task(session, [(entrance, [old]), (exit_, [old, entrance])])
    return task, old, entrance, exit_


def test_check_accepts_the_spec_shape(session):
    task, old, entrance, _ = relate_input(session)
    kinds.HANDLERS["relate"].check(task, {"words": [
        answer(2, [(entrance, "반의", ""), (old, "유의", "차이")], [("玄関", "げんかん", "유의")]), answer(1),
    ]})


@pytest.mark.parametrize(("broken", "said"), [
    (lambda out: out.pop("words"), "키가"),
    (lambda out: out["words"].pop(), "입력의 단어가 모두 있지 않다"),
    (lambda out: out["words"].append(dict(out["words"][0])), "두 번 나온다"),
    (lambda out: out["words"][0].update(ref=3), "ref가 입력에 없다"),
    (lambda out: out["words"][0].pop("others"), "키가"),
    (lambda out: out["words"][0].update(unsure=False), "키가"),
    (lambda out: out["words"][0].update(relations=None), "배열이 아니다"),
    (lambda out: out["words"][0]["relations"][0].update(kind="비슷"), "kind는"),
    (lambda out: out["words"][0]["relations"][0].update(kind=["유의"]), "kind는"),
    (lambda out: out["words"][0]["relations"][0].update(id="12"), "id가 정수가 아니다"),
    (lambda out: out["words"][0]["relations"][0].update(note=None), "note가 글이 아니다"),
    (lambda out: out["words"][0]["relations"].append(dict(out["words"][0]["relations"][0])), "두 번 나온다"),
    (lambda out: out["words"][0]["relations"][0].pop("kind"), "키가"),
    (lambda out: out["words"][0]["relations"].append("유의"), "객체가 아니다"),
    (lambda out: out["words"][0]["others"][0].update(kind="?"), "kind는"),
    (lambda out: out["words"][0]["others"][0].update(surface=" "), "surface가 비어 있다"),
    (lambda out: out["words"][0]["others"][0].update(reading=None), "reading이 글이 아니다"),
    (lambda out: out["words"][0]["others"][0].update(note=""), "키가"),
    (lambda out: out["words"][0]["others"][0].update(surface="\ud800"), "surface가 비어 있다"),
    (lambda out: out["words"][0]["relations"][0].update(note="\ud800"), "note가 글이 아니다"),
])
def test_check_refuses_wrong_shapes(session, broken, said):
    task, old, entrance, _ = relate_input(session)
    output = {"words": [answer(2, [(entrance, "반의", "")], [("玄関", "げんかん", "유의")]), answer(1)]}
    broken(output)
    with pytest.raises(kinds.OutputError, match=said):
        kinds.HANDLERS["relate"].check(task, output)


# 결과 넣기

def test_result_links_both_ways_and_others_only_in_vocabulary(session, client):
    task, old, entrance, exit_ = relate_input(session)
    add_word(session, "ドア", "ドア", "문", pos="명사")
    session.commit()
    response = send(client, task, answer(1), answer(2, [
        (entrance, "반의", "쓰지 않는 글"), (old, "유의", "  人口는   사람의 수 "),
    ], [("ドア", "どあ", "유의"), ("玄関", "げんかん", "유의"), ("出口", "でぐち", "동의"), ("入口", "いりぐち", "유의")]))
    assert (response.status_code, response.json()) == (200, {"status": "끝남"})
    # 차이는 유의에만 남는다. others는 앞의 셋만, 단어장에 있는 것만 잇는다(자기 자신과 이미 고른 후보는 뺀다).
    assert relations(session) == [
        ("入口", "出口", "반의", None, "에이전트"),
        ("人口", "出口", "유의", "人口는 사람의 수", "에이전트"),
        ("出口", "ドア", "유의", None, "에이전트"),
    ]

    def related(word):
        detail = client.get(f"/api/words/{word.id}").json()["relations"]
        return {kind: [(item["word"]["surface"], item["note"]) for item in items] for kind, items in detail.items()}

    # 관계는 한 줄이고 양쪽에서 보인다.
    assert related(exit_) == {"동의": [], "유의": [("人口", "人口는 사람의 수"), ("ドア", None)], "반의": [("入口", None)]}
    assert related(entrance) == {"동의": [], "유의": [], "반의": [("出口", None)]}
    assert related(old) == {"동의": [], "유의": [("出口", "人口는 사람의 수")], "반의": []}


def test_same_pair_is_stored_once(session, client):
    task, old, entrance, exit_ = relate_input(session)
    later = relate_task(session, [(exit_, [entrance])])
    # 入口의 줄이 뒤의 단어 出口를 others로 먼저 댔다. 出口는 그 줄의 후보가 아니어서 relations로 온 것은 버린다.
    send(client, task, answer(1, [(exit_, "유의", "버려진다")], [("出口", "でぐち", "유의")]), answer(2))
    assert relations(session) == [("入口", "出口", "유의", None, "에이전트")]
    # 出口의 줄이 후보로 받은 入口를 판단하면 같은 줄의 종류와 차이를 새로 적는다. 줄이 늘지 않는다.
    send(client, later, answer(1, [(entrance, "반의", "")], [("入口", "いりぐち", "유의")]))
    assert relations(session) == [("入口", "出口", "반의", None, "에이전트")]

    # others는 이미 이어진 짝을 고치지 않는다. 그 줄의 후보였던 단어(入口)를 others로 대도 잇지 않는다.
    again = relate_task(session, [(old, [entrance])])
    send(client, again, answer(1, [], [("出口", "でぐち", "동의"), ("入口", "いりぐち", "유의")]))
    assert relations(session) == [
        ("入口", "出口", "반의", None, "에이전트"), ("人口", "出口", "동의", None, "에이전트"),
    ]
    third = relate_task(session, [(entrance, [])])
    send(client, third, answer(1, [], [("出口", "でぐち", "유의"), ("人口", "じんこう", "유의")]))
    assert relations(session) == [
        ("入口", "出口", "반의", None, "에이전트"), ("人口", "出口", "동의", None, "에이전트"),
        ("人口", "入口", "유의", None, "에이전트"),
    ]


def test_same_pair_twice_in_one_answer_is_one_line(session, client):
    task, old, entrance, exit_ = relate_input(session)
    add_word(session, "ドア", "ドア", "문")
    session.commit()
    # 같은 단어를 others에 두 번 대도, 앞 줄의 others와 뒤 줄의 relations가 같은 짝이어도 한 줄이다.
    response = send(
        client, task,
        answer(1, [], [("ドア", "ドア", "유의"), ("ドア", "どあ", "반의"), ("出口", "でぐち", "유의")]),
        answer(2, [(entrance, "반의", "")]),
    )
    assert response.status_code == 200
    assert relations(session) == [("入口", "ドア", "유의", None, "에이전트"), ("入口", "出口", "반의", None, "에이전트")]


def test_only_the_first_three_others_are_taken(session, client):
    task, old, entrance, exit_ = relate_input(session)
    for surface in ("戸", "門", "扉", "窓"):
        add_word(session, surface, "と" + surface, "문")
    session.commit()
    # 읽기는 가타카나를 히라가나로 바꿔 견준다. 앞뒤의 빈칸은 뗀다.
    send(client, task, answer(1, [], [
        (" 戸 ", "ト戸", "유의"), ("門", "と門", "유의"), ("없는말", "ない", "유의"), ("窓", "と窓", "유의"),
    ]), answer(2))
    assert relations(session) == [("入口", "戸", "유의", None, "에이전트"), ("入口", "門", "유의", None, "에이전트")]


def test_huge_and_unknown_ids_are_dropped(session, client):
    task, old, entrance, exit_ = relate_input(session)
    output = {"words": [answer(1), answer(2, [(entrance, "반의", "")])]}
    output["words"][1]["relations"] += [
        {"id": 2 ** 63, "kind": "유의", "note": ""}, {"id": 10 ** 30, "kind": "유의", "note": ""},
        {"id": 0, "kind": "유의", "note": ""}, {"id": -1, "kind": "유의", "note": ""},
        {"id": exit_.id, "kind": "유의", "note": ""}, {"id": 999999, "kind": "유의", "note": ""},
    ]
    assert claim(client, kinds=["relate"])["task"]["id"] == task.id
    response = client.post(f"/api/agent/tasks/{task.id}/result", json={"output": output, "tokens": 1})
    assert (response.status_code, response.json()) == (200, {"status": "끝남"})
    assert relations(session) == [("入口", "出口", "반의", None, "에이전트")]


def test_edited_and_my_relations_are_not_overwritten(session, client):
    task, old, entrance, exit_ = relate_input(session)
    session.add_all([
        WordRelation(word_a_id=entrance.id, word_b_id=exit_.id, kind="유의", note="내가 고친 차이", created_by="에이전트", edited=True),
        WordRelation(word_a_id=old.id, word_b_id=exit_.id, kind="동의", created_by="나"),
    ])
    session.commit()
    response = send(client, task, answer(1), answer(2, [(entrance, "반의", ""), (old, "유의", "새 차이")]))
    assert response.status_code == 200
    # 종류가 달라도 같은 짝에 줄을 더하지 않는다.
    assert relations(session) == [
        ("入口", "出口", "유의", "내가 고친 차이", "에이전트"), ("人口", "出口", "동의", None, "나"),
    ]


def test_missing_note_is_read_as_empty(session, client):
    task, old, entrance, exit_ = relate_input(session)
    output = {"words": [answer(1), answer(2, [(entrance, "반의", ""), (old, "유의", "")])]}
    for relation in output["words"][1]["relations"]:
        del relation["note"]
    assert claim(client, kinds=["relate"])["task"]["id"] == task.id
    assert client.post(f"/api/agent/tasks/{task.id}/result", json={"output": output, "tokens": 1}).status_code == 200
    assert relations(session) == [("入口", "出口", "반의", None, "에이전트"), ("人口", "出口", "유의", None, "에이전트")]


def test_deleted_words_are_skipped(session, client):
    task, old, entrance, exit_ = relate_input(session)
    session.delete(old)
    session.commit()
    response = send(client, task, answer(1, [(old, "유의", "없는 단어")]), answer(2, [(old, "유의", ""), (entrance, "반의", "")]))
    assert response.status_code == 200
    assert relations(session) == [("入口", "出口", "반의", None, "에이전트")]

    # 대상 단어가 지워졌으면 그 줄을 건너뛴다.
    gone = relate_task(session, [(exit_, [entrance]), (entrance, [exit_])])
    session.execute(delete(WordRelation))
    session.delete(exit_)
    session.commit()
    response = send(client, gone, answer(1, [(entrance, "유의", "")]), answer(2, [(exit_, "유의", "")]))
    assert response.status_code == 200 and relations(session) == []


def test_wrong_shape_is_sent_back(session, client):
    task, _, entrance, _ = relate_input(session)
    response = send(client, task, answer(2, [(entrance, "비슷", "")]))
    assert response.status_code == 400 and "kind는" in response.json()["message"]
    session.expire_all()
    assert (task.status, task.attempts) == ("대기", 1) and relations(session) == []


def test_imported_relate_closes_the_run(session, client, notes):
    write(notes, "0001.md", CARD.format(more=""))
    run = run_import(session, get_settings())
    for task in session.scalars(select(Task).where(Task.kind != "relate")):
        session.delete(task)
    session.commit()
    task, = relate_tasks(session)
    old, moon = (session.scalar(select(Word).where(Word.reading == reading)) for reading in ("はんぺん", "はんげつ"))
    assert not moon.agent_done
    send(client, task, answer(1, [(old, "유의", "차이")]), tokens=4321)
    session.expire_all()
    assert moon.agent_done and session.get(Run, run.id).finished_at is not None
    assert session.get(Run, run.id).tokens == 4321
    assert client.get(f"/api/words/{moon.id}").json()["processing"] is None


# 작업꾼

def test_worker_runs_relate_with_medium_reasoning(session, client, post, hermes, monkeypatch):
    task, old, entrance, exit_ = relate_input(session)
    commands = []
    popen = worker.subprocess.Popen

    def record(command, **options):
        commands.append(command)
        return popen(command, **options)

    monkeypatch.setattr(worker.subprocess, "Popen", record)
    merge = add_task(session, "merge_glosses", target={"word": [old.id]}, payload={
        "word": {"surface": "人口", "reading": "じんこう"}, "sources": [{"card": "口", "glosses": ["인구"]}],
    })
    done, lines = run_worker(post, hermes)
    assert done == 2 and "relate" in lines[0] and "끝남" in lines[0]
    by_kind = {"relate" if "candidates" in command[2] else "merge_glosses": command for command in commands}
    # 추론의 세기는 relate에만 준다. 다른 종류의 호출은 그대로다.
    assert by_kind["relate"][-2:] == ["--reasoning", "medium"] and "--reasoning" not in by_kind["merge_glosses"]
    assert reasoning("relate") == "medium" and reasoning("check_words") is None
    # 가짜 hermes는 단어마다 첫 후보를 유의로 고른다.
    assert relations(session) == [
        ("人口", "入口", "유의", "차이", "에이전트"), ("人口", "出口", "유의", "차이", "에이전트"),
    ]
    session.expire_all()
    assert (task.status, merge.status) == ("끝남", "끝남")

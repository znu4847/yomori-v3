import sys

import pytest
from sqlalchemy import select

from test_agent_queue import add_task, claim, client, clock  # noqa: F401
from test_relate import add_word
from test_worker import hermes, post, run_worker  # noqa: F401
from yomori import worker
from yomori.agent import kinds
from yomori.agent.prompts import EXAMPLES, INSTRUCTIONS, reasoning
from yomori.agent.recheck_prompt import NOT_RELATED
from yomori.importer import recheck
from yomori.models import Task, WordRelation


def relate(session, one, other, kind="유의", note=None, created_by="에이전트", **fields):
    a, b = sorted((one, other), key=lambda word: word.id)
    relation = WordRelation(word_a=a, word_b=b, kind=kind, note=note, created_by=created_by, **fields)
    session.add(relation)
    session.flush()
    return relation


@pytest.fixture
def words(session):
    names = [
        ("説明", "せつめい", "설명"), ("解説", "かいせつ", "해설"), ("釈明", "しゃくめい", "해명"),
        ("食事", "しょくじ", "식사"), ("朝食", "ちょうしょく", "아침 식사"), ("上昇", "じょうしょう", "상승"),
        ("下降", "かこう", "하강"), ("返送", "へんそう", "반송"), ("搬送", "はんそう", "반송"),
    ]
    found = {surface: add_word(session, surface, reading, gloss) for surface, reading, gloss in names}
    session.commit()
    return found


def pairs(session):
    session.expire_all()
    return [
        (row.word_a.surface, row.word_b.surface, row.kind, row.note, row.created_by)
        for row in session.scalars(select(WordRelation).order_by(WordRelation.id))
    ]


def recheck_tasks(session, *statuses):
    return list(session.scalars(
        select(Task).where(Task.kind == "recheck_relations", Task.status.in_(statuses or ("대기",))).order_by(Task.id)
    ))


def verdict(ref, verdict, kind="", note="", reason="까닭"):
    return {"ref": ref, "verdict": verdict, "kind": kind, "note": note, "reason": reason}


def send(client, task, *answers, tokens=100):
    assert claim(client, kinds=["recheck_relations"])["task"]["id"] == task.id
    return client.post(f"/api/agent/tasks/{task.id}/result", json={"output": {"pairs": list(answers)}, "tokens": tokens})


# 올리기

def test_only_agent_relations_not_edited_are_queued(session, words):
    w = words
    first = relate(session, w["説明"], w["解説"], note="解説는 풀어 주는 것")
    relate(session, w["説明"], w["釈明"], kind="동의", created_by="나")
    relate(session, w["食事"], w["朝食"], edited=True)
    last = relate(session, w["上昇"], w["下降"], kind="반의")
    session.commit()
    (ids, payload), = recheck.recheck_batches(session, recheck.waiting_relations(session))
    assert ids == [first.id, last.id]
    assert payload == {"pairs": [
        {"ref": 1, "kind": "유의", "note": "解説는 풀어 주는 것",
         "a": {"surface": "説明", "reading": "せつめい", "glosses": ["설명"], "pos": "명사"},
         "b": {"surface": "解説", "reading": "かいせつ", "glosses": ["해설"], "pos": "명사"}},
        {"ref": 2, "kind": "반의", "note": "",
         "a": {"surface": "上昇", "reading": "じょうしょう", "glosses": ["상승"], "pos": "명사"},
         "b": {"surface": "下降", "reading": "かこう", "glosses": ["하강"], "pos": "명사"}},
    ]}


def test_batches_follow_the_size(session, words):
    w = words
    relate(session, w["説明"], w["解説"])
    relate(session, w["説明"], w["釈明"])
    relate(session, w["食事"], w["朝食"])
    session.commit()
    batches = recheck.recheck_batches(session, recheck.waiting_relations(session), size=2)
    assert [len(ids) for ids, _ in batches] == [2, 1]
    assert [row["ref"] for row in batches[1][1]["pairs"]] == [1]


def run_main(monkeypatch, capsys, *args):
    monkeypatch.setattr(sys, "argv", ["recheck", *args])
    recheck.main()
    return capsys.readouterr().out


def test_command_measures_by_default_and_queues_with_the_flag(session, words, monkeypatch, capsys):
    w = words
    relate(session, w["説明"], w["解説"], note="차이")
    relate(session, w["食事"], w["朝食"])
    relate(session, w["上昇"], w["下降"], kind="반의")
    session.commit()
    out = run_main(monkeypatch, capsys, "--batch", "2")
    assert "다시 볼 관계 3개 반의 1, 유의 2" in out and "빈 note인 유의 1개" in out and "작업 2개(묶음 2)" in out
    assert recheck_tasks(session) == []

    out = run_main(monkeypatch, capsys, "--batch", "2", "--enqueue")
    assert "작업 2개를 올렸다" in out
    queued = recheck_tasks(session)
    assert [task.target["relation"] for task in queued] == [[1, 2], [3]]
    assert {(task.origin, task.run_id) for task in queued} == {("넣기", None)}

    # 이미 올린 관계는 다시 올리지 않는다. 실패한 작업의 관계는 다시 올린다.
    assert "다시 볼 관계 0개" in run_main(monkeypatch, capsys, "--enqueue")
    queued[1].status = "실패"
    session.commit()
    out = run_main(monkeypatch, capsys, "--enqueue")
    assert "다시 볼 관계 1개" in out and "작업 1개를 올렸다" in out
    assert recheck_tasks(session)[-1].target == {"relation": [3]}


# 모양 검사

def spec_task(session, words):
    w = words
    relate(session, w["説明"], w["解説"], note="解説는 전문가가 알기 쉽게 풀어 주는 것")
    relate(session, w["食事"], w["朝食"])
    relate(session, w["説明"], w["釈明"], kind="동의")
    session.commit()
    task, = recheck.enqueue_recheck(session)
    session.commit()
    return task


def test_check_accepts_the_spec_shape(session, words):
    task = spec_task(session, words)
    kinds.HANDLERS["recheck_relations"].check(task, EXAMPLES["recheck_relations"])
    # kind와 note가 빠진 것은 빈 것으로 본다.
    kinds.HANDLERS["recheck_relations"].check(task, {"pairs": [
        {"ref": 2, "verdict": "지움", "reason": ""}, {"ref": 1, "verdict": "남김", "reason": "까닭"},
        {"ref": 3, "verdict": "바꿈", "kind": "반의", "reason": "까닭"},
    ]})


@pytest.mark.parametrize("broken", [
    {"pairs": [verdict(1, "남김"), verdict(2, "남김")]},
    {"pairs": [verdict(1, "남김"), verdict(2, "남김"), verdict(2, "지움")]},
    {"pairs": [verdict(1, "남김"), verdict(2, "남김"), verdict(4, "남김")]},
    {"pairs": [verdict(1, "남김"), verdict(2, "남김"), verdict(3, "고침")]},
    {"pairs": [verdict(1, "남김"), verdict(2, "남김"), verdict(3, "바꿈")]},
    {"pairs": [verdict(1, "남김"), verdict(2, "남김"), verdict(3, "바꿈", kind="비슷")]},
    {"pairs": [verdict(1, "남김"), verdict(2, "남김"), {"ref": 3, "verdict": "남김"}]},
    {"pairs": [verdict(1, "남김"), verdict(2, "남김"), {**verdict(3, "남김"), "id": 5}]},
    {"pairs": [verdict(1, "남김"), verdict(2, "남김"), verdict(3, "남김", note="\ud800")]},
    {"pairs": [verdict(1, "남김"), verdict(2, "남김"), verdict(3, "남김", reason=3)]},
    {"pairs": [verdict(1, "남김"), verdict(2, "남김"), "남김"]},
    {"pairs": [], "extra": []},
])
def test_check_refuses_wrong_shapes(session, words, broken):
    task = spec_task(session, words)
    with pytest.raises(kinds.OutputError):
        kinds.HANDLERS["recheck_relations"].check(task, broken)


# 넣기

def test_verdicts_keep_delete_change_and_fill_notes(session, client, words):
    w = words
    relate(session, w["説明"], w["解説"], note="이미 적힌 차이")
    relate(session, w["食事"], w["朝食"])
    relate(session, w["説明"], w["釈明"], kind="동의")
    relate(session, w["上昇"], w["下降"], kind="유의", note="반대인데 유의로 이었다")
    relate(session, w["返送"], w["搬送"], kind="동의")
    relate(session, w["解説"], w["釈明"])
    session.commit()
    task, = recheck.enqueue_recheck(session)
    session.commit()
    response = send(
        client, task,
        verdict(1, "남김", note="덮지 않는다"),
        verdict(2, "지움"),
        verdict(3, "바꿈", kind="유의", note=" 釈明은  비난에 대해 밝히는 것 "),
        verdict(4, "바꿈", kind="반의", note="반의에는 적지 않는다"),
        verdict(5, "지움"),
        verdict(6, "남김", note="解説는 풀어 주고 釈明은 변명한다"),
    )
    assert response.status_code == 200
    assert pairs(session) == [
        ("説明", "解説", "유의", "이미 적힌 차이", "에이전트"),
        ("説明", "釈明", "유의", "釈明은 비난에 대해 밝히는 것", "에이전트"),
        ("上昇", "下降", "반의", None, "에이전트"),
        ("解説", "釈明", "유의", "解説는 풀어 주고 釈明은 변명한다", "에이전트"),
    ]
    session.expire_all()
    assert task.status == "끝남"


def test_same_kind_change_is_a_keep_and_empty_note_stays_empty(session, client, words):
    w = words
    relate(session, w["食事"], w["朝食"])
    relate(session, w["上昇"], w["下降"], kind="반의")
    session.commit()
    task, = recheck.enqueue_recheck(session)
    session.commit()
    assert send(client, task, verdict(1, "바꿈", kind="유의"), verdict(2, "남김", kind="유의")).status_code == 200
    assert pairs(session) == [("食事", "朝食", "유의", None, "에이전트"), ("上昇", "下降", "반의", None, "에이전트")]


def test_relations_changed_while_waiting_are_left_alone(session, client, words):
    w = words
    edited = relate(session, w["説明"], w["解説"])
    removed = relate(session, w["食事"], w["朝食"])
    mine = relate(session, w["返送"], w["搬送"])
    retyped = relate(session, w["説明"], w["釈明"])
    relate(session, w["上昇"], w["下降"], kind="반의")
    session.commit()
    task, = recheck.enqueue_recheck(session)
    # 작업이 기다리는 동안 내가 고치고, 지우고, 종류를 바꿨다.
    edited.edited, edited.note = True, "내가 적은 차이"
    session.delete(removed)
    retyped.kind = "동의"
    # 표현을 넣을 때처럼 만든 쪽이 나로 바뀌었다. edited는 켜지지 않는다.
    mine.created_by = "나"
    session.commit()
    response = send(client, task, *(verdict(ref, "지움") for ref in range(1, 6)))
    assert response.status_code == 200
    # 그대로였던 짝(上昇~下降)만 지워졌다.
    assert pairs(session) == [
        ("説明", "解説", "유의", "내가 적은 차이", "에이전트"), ("返送", "搬送", "유의", None, "나"),
        ("説明", "釈明", "동의", None, "에이전트"),
    ]


def test_change_to_a_kind_i_already_made_leaves_the_line(session, client, words):
    w = words
    relate(session, w["説明"], w["釈明"], kind="유의", note="에이전트의 차이")
    relate(session, w["説明"], w["釈明"], kind="동의", created_by="나")
    session.commit()
    task, = recheck.enqueue_recheck(session)
    session.commit()
    assert task.target == {"relation": [1]}
    assert send(client, task, verdict(1, "바꿈", kind="동의")).status_code == 200
    assert pairs(session) == [("説明", "釈明", "유의", "에이전트의 차이", "에이전트"), ("説明", "釈明", "동의", None, "나")]


def test_two_agent_lines_of_one_pair_in_one_batch(session, client, words):
    # 단어를 합치면 한 짝에 에이전트의 줄이 둘 생길 수 있다. 앞의 바꿈과 지움을 뒤의 짝이 본다.
    w = words
    relate(session, w["説明"], w["釈明"], kind="유의", note="차이")
    relate(session, w["説明"], w["釈明"], kind="동의")
    relate(session, w["上昇"], w["下降"], kind="반의")
    relate(session, w["上昇"], w["下降"], kind="유의", note="차이")
    session.commit()
    task, = recheck.enqueue_recheck(session)
    session.commit()
    response = send(
        client, task, verdict(1, "바꿈", kind="반의"), verdict(2, "바꿈", kind="반의"),
        verdict(3, "지움"), verdict(4, "바꿈", kind="반의"),
    )
    assert response.status_code == 200
    assert pairs(session) == [
        ("説明", "釈明", "반의", None, "에이전트"), ("説明", "釈明", "동의", None, "에이전트"),
        ("上昇", "下降", "반의", None, "에이전트"),
    ]


def test_wrong_shape_is_sent_back(session, client, words):
    task = spec_task(session, words)
    response = send(client, task, verdict(1, "남김"))
    assert response.status_code == 400
    session.expire_all()
    assert (task.status, task.attempts) == ("대기", 1)
    assert len(pairs(session)) == 3


# 큐와 작업꾼

def test_recheck_waits_behind_other_work_and_holds_no_words(session, client, words):
    w = words
    relate(session, w["食事"], w["朝食"])
    session.commit()
    task, = recheck.enqueue_recheck(session)
    other = add_task(session, "merge_glosses", target={"word": [w["食事"].id]}, payload={
        "word": {"surface": "食事", "reading": "しょくじ"}, "sources": [{"card": "食", "glosses": ["식사"]}],
    })
    assert claim(client)["task"]["id"] == other.id
    assert claim(client)["task"]["id"] == task.id


def test_worker_runs_recheck_with_medium_reasoning(session, client, post, hermes, monkeypatch, words):
    w = words
    relate(session, w["返送"], w["搬送"])
    relate(session, w["食事"], w["朝食"])
    session.commit()
    recheck.enqueue_recheck(session)
    session.commit()
    commands = []
    popen = worker.subprocess.Popen

    def record(command, **options):
        commands.append(command)
        return popen(command, **options)

    monkeypatch.setattr(worker.subprocess, "Popen", record)
    done, lines = run_worker(post, hermes)
    assert done == 1 and "recheck_relations" in lines[0] and "끝남" in lines[0]
    assert commands[0][-2:] == ["--reasoning", "medium"] and reasoning("recheck_relations") == "medium"
    # 가짜 hermes는 첫 짝을 지우고 나머지를 남긴다. 빈 유의 차이는 채운다.
    assert pairs(session) == [("食事", "朝食", "유의", "차이", "에이전트")]


# 지시문

def test_relate_and_recheck_share_the_rules():
    assert NOT_RELATED in INSTRUCTIONS["relate"] and NOT_RELATED in INSTRUCTIONS["recheck_relations"]
    assert '위의 "잇지 않는 짝"은 others에도 똑같이 쓴다' in INSTRUCTIONS["relate"]

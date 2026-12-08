"""v3: 방식 A(작업별 도구). check_words, relate, example만 도구를 쓰는 지시문으로 돈다."""
import json
import sys
from pathlib import Path

import pytest
from sqlalchemy import select

from test_agent_mode import CARD
from test_agent_queue import claim, client, clock, word_with_glosses  # noqa: F401  (fixture)
from test_import_run import notes, write  # noqa: F401  (fixture)
from test_worker import hermes, post, run_worker  # noqa: F401  (fixture)
from yomori import worker
from yomori.agent.prompts import COMMON, EXAMPLES, INSTRUCTIONS, build_prompt, toolset
from yomori.agent.tool_prompts import (
    INSTRUCTIONS_A, PROFILE, TOOL_HEADER, mode_toolset, prompt_version, uses_tools,
)
from yomori.config import get_settings
from yomori.importer.example import EXAMPLE_BATCH_A, enqueue_examples
from yomori.importer.run import run_import
from yomori.importer.tasks import CHECK_WORDS_A_WORDS, check_word_chunks, mode_a_input
from yomori.models import Run, Task

CHECK_INPUT = {
    "cards": [{"card": 1, "kanji": {"char": "工", "meaning": "장인 공"}}],
    "words": [
        {"ref": 1, "card": 1, "surface": "工場", "reading": "こうじょう", "glosses": ["공장"],
         "in_dict": True, "dict_en": ["factory", "plant"]},
        {"ref": 2, "card": 1, "surface": "工面", "reading": "くめん", "glosses": ["공면"],
         "in_dict": True, "dict_en": ["contrivance"]},
    ],
}
RELATE_INPUT = {"words": [
    {"ref": 1, "surface": "説明", "reading": "せつめい", "glosses": ["설명"], "pos": "명사",
     "candidates": [{"id": 120, "surface": "解説", "reading": "かいせつ", "glosses": ["해설"], "why": "한자"}]},
]}
EXAMPLE_INPUT = {"words": [
    {"ref": 1, "surface": "勘案", "reading": "かんあん", "glosses": ["감안"], "pos": "명사", "count": 2, "existing": []},
]}


def test_mode_a_check_words_input_has_no_dictionary_fields():
    shaped = mode_a_input("check_words", CHECK_INPUT, {"word": [5, 6]})
    assert shaped["cards"] == CHECK_INPUT["cards"]
    for row in shaped["words"]:
        assert "in_dict" not in row and "dict_en" not in row
        assert {"ref", "card", "surface", "reading", "glosses"} <= set(row)
    # 저장된 입력은 바꾸지 않는다.
    assert "in_dict" in CHECK_INPUT["words"][0]


def test_mode_a_relate_input_has_ids_and_no_candidate_glosses():
    shaped = mode_a_input("relate", RELATE_INPUT, {"word": [812]})
    row, = shaped["words"]
    assert list(row)[:2] == ["ref", "id"] and row["id"] == 812
    assert row["glosses"] == ["설명"] and row["pos"] == "명사"
    assert row["candidates"] == [{"id": 120, "surface": "解説", "reading": "かいせつ", "why": "한자"}]
    assert RELATE_INPUT["words"][0]["candidates"][0]["glosses"] == ["해설"]


def test_mode_a_example_input_has_ids():
    shaped = mode_a_input("example", EXAMPLE_INPUT, {"word": [44]})
    assert shaped["words"] == [{"ref": 1, "id": 44, **{k: v for k, v in EXAMPLE_INPUT["words"][0].items() if k != "ref"}}]


def test_other_kinds_are_not_shaped():
    payload = {"words": [{"ref": 1, "surface": "明", "kanji": []}]}
    assert mode_a_input("reading_type", payload, {"word": [1]}) is payload


def test_mode_a_prompt_mentions_task_id_and_tools():
    for kind, task_input, tools in [
        ("check_words", CHECK_INPUT, ["lookup_word", "lookup_kanji"]),
        ("relate", RELATE_INPUT, ["find_related", "lookup_word"]),
        ("example", EXAMPLE_INPUT, ["check_example"]),
    ]:
        prompt = build_prompt(kind, task_input, mode="A", task_id=7)
        assert prompt.startswith(f"{COMMON}\n\n")
        assert "이 작업의 task_id는 7이다" in prompt
        assert "{task_id}" not in prompt
        for name in tools:
            assert name in prompt, (kind, name)
        assert INSTRUCTIONS_A[kind] in prompt
        example = json.dumps(EXAMPLES[kind], ensure_ascii=False)
        assert f"\n\n출력\n{example}\n\n입력\n" in prompt


def test_mode_a_prompt_needs_task_id():
    with pytest.raises(ValueError):
        build_prompt("check_words", CHECK_INPUT, mode="A")


def test_v2_prompt_unchanged():
    for kind, task_input in [("check_words", CHECK_INPUT), ("relate", RELATE_INPUT), ("example", EXAMPLE_INPUT)]:
        example = json.dumps(EXAMPLES[kind], ensure_ascii=False)
        value = json.dumps(task_input, ensure_ascii=False, separators=(",", ":"))
        expected = f"{COMMON}\n\n{INSTRUCTIONS[kind]}\n\n출력\n{example}\n\n입력\n{value}"
        assert build_prompt(kind, task_input) == expected
        assert build_prompt(kind, task_input, mode="v2", task_id=3) == expected
        assert "task_id" not in expected


def test_kinds_without_tools_keep_v2_prompt_in_mode_a():
    payload = {"word": {"surface": "明朝"}}
    assert build_prompt("merge_glosses", payload, mode="A", task_id=3) == build_prompt("merge_glosses", payload)
    assert not uses_tools("merge_glosses", "A") and uses_tools("relate", "A") and not uses_tools("relate", "v2")


def test_prompt_version():
    assert [prompt_version(kind, "A") for kind in ("check_words", "relate", "example")] == ["A-1"] * 3
    assert prompt_version("categorize", "A") == "v2"
    assert prompt_version("check_words", "v2") == "v2"


def test_toolsets():
    assert mode_toolset("A") == "mcp-yomori-a"
    assert toolset("check_words", "A") == "mcp-yomori-a"
    assert toolset("check_words") == toolset("check_words", "v2") == "todo"
    assert toolset("categorize", "A") == "todo"
    assert TOOL_HEADER.count("{task_id}") == 1


def hermes_args(hermes, tmp_path, monkeypatch, kind, mode):
    record = tmp_path / f"args-{kind}-{mode}.json"
    monkeypatch.setenv("FAKE_HERMES_ARGS", str(record))
    run = worker.run_hermes(hermes, build_prompt(kind, CHECK_INPUT, mode=mode, task_id=1), kind, 30, mode=mode)
    assert run.returncode == 0, run.stderr
    return json.loads(record.read_text(encoding="utf-8"))


def test_run_hermes_mode_a_uses_profile_and_toolset(hermes, tmp_path, monkeypatch):
    args = hermes_args(hermes, tmp_path, monkeypatch, "check_words", "A")
    assert args[:2] == ["-p", PROFILE]
    assert args[args.index("-t") + 1] == "mcp-yomori-a"
    assert args[args.index("-z") + 1].count("task_id는 1이다") == 1
    # v2와 도구를 쓰지 않는 종류는 기본 프로필과 v2의 도구 모음 그대로다.
    for kind, mode in [("check_words", "v2"), ("merge_glosses", "A")]:
        args = hermes_args(hermes, tmp_path, monkeypatch, kind, mode)
        assert "-p" not in args and args[args.index("-t") + 1] == "todo"


def test_claim_gives_mode_a_input_and_records_prompt_version(session, client, notes):
    write(notes, "0001.md", CARD)
    run = run_import(session, get_settings(), mode="A")
    stored = session.scalars(select(Task).where(Task.kind == "check_words")).one()
    assert stored.mode == "A" and "in_dict" in stored.input["words"][0]
    got = claim(client, kinds=["check_words"])["task"]
    assert got["mode"] == "A" and got["id"] == stored.id
    assert all("in_dict" not in row and "dict_en" not in row for row in got["input"]["words"])
    session.expire_all()
    assert stored.prompt_version == "A-1" and "in_dict" in stored.input["words"][0]
    assert run.mode == "A"


def test_claim_of_v2_task_records_v2(session, client, notes):
    write(notes, "0001.md", CARD)
    run_import(session, get_settings())
    got = claim(client, kinds=["check_words"])["task"]
    assert got["mode"] == "v2" and "in_dict" in got["input"]["words"][0]
    session.expire_all()
    assert session.get(Task, got["id"]).prompt_version == "v2"


def test_worker_runs_mode_a_task(session, client, post, hermes, notes, tmp_path, monkeypatch):
    write(notes, "0001.md", CARD)
    run_import(session, get_settings(), mode="A")
    record = tmp_path / "args.json"
    monkeypatch.setenv("FAKE_HERMES_ARGS", str(record))
    done, lines = run_worker(post, hermes, kinds=["check_words"])
    assert done == 1 and "끝남" in lines[0], lines
    task = session.scalars(select(Task).where(Task.kind == "check_words")).one()
    session.refresh(task)
    assert (task.status, task.prompt_version) == ("끝남", "A-1")
    args = json.loads(record.read_text(encoding="utf-8"))
    assert args[:2] == ["-p", PROFILE]
    prompt = args[args.index("-z") + 1]
    assert f"이 작업의 task_id는 {task.id}이다" in prompt and '"in_dict"' not in prompt


def test_check_word_chunks_by_cards_and_words():
    def group(words):
        return ({"kanji": None, "note": "n"}, list(range(words)), [{}] * words)
    groups = [group(4)] * 7
    assert [len(chunk) for chunk in check_word_chunks(groups, "v2")] == [5, 2]
    # A는 카드 다섯 장까지, 단어 CHECK_WORDS_A_WORDS개까지 묶는다.
    sizes = [sum(len(ids) for _, ids, _ in chunk) for chunk in check_word_chunks([group(12)] * 4, "A")]
    assert all(size <= CHECK_WORDS_A_WORDS for size in sizes) and sum(sizes) == 48
    assert [len(chunk) for chunk in check_word_chunks([group(CHECK_WORDS_A_WORDS + 5), group(1)], "A")] == [1, 1]
    assert [len(chunk) for chunk in check_word_chunks([group(2)] * 7, "A")] == [5, 2]


def test_mode_a_example_batch(session):
    words = [word_with_glosses(session, f"뜻{n}", surface=f"単語{n}", reading=f"たんご{n}") for n in range(EXAMPLE_BATCH_A + 2)]
    run = Run(mode="A")
    session.add(run)
    session.flush()
    assert enqueue_examples(session, words, run=run) == 2
    v2 = Run(mode="v2")
    session.add(v2)
    session.flush()
    for task in session.scalars(select(Task)):
        session.delete(task)
    session.flush()
    assert enqueue_examples(session, words, run=v2) == 1

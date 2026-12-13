"""사전의 참조(xref)와 반의어(ant): 사전의 사본, 단어장에 없는 말(출처 "사전"), 관련어의 후보(명세 "화면/v3 단어 상세")."""
import json
import sqlite3

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from helpers import BACKEND_OPTIONS
from test_agent_queue import clock  # noqa: F401  (fixture)
from test_import_run import KANJI_SAMPLE, notes, write  # noqa: F401  (fixture)
from test_relate import add_word, relations
from yomori import import_queue, outside
from yomori.config import get_settings
from yomori.importer.relate import find_candidates, load_vocabulary
from yomori.importer.run import run_import
from yomori.jmdict.load import load, ref_rows
from yomori.jmdict.lookup import open_dictionary
from yomori.jmdict.refs import links, references
from yomori.kanjidic.load import load as load_kanji
from yomori.main import create_app
from yomori.models import Task, Word, WordOutside


def entry(entry_id, kanji, kana, gloss, *, related=(), antonym=(), applies_to_kana=("*",)):
    return {
        "id": entry_id,
        "kanji": [{"common": True, "text": text, "tags": []} for text in kanji],
        "kana": [{"common": True, "text": kana, "tags": [], "appliesToKanji": ["*"]}],
        "sense": [{
            "partOfSpeech": ["n"], "appliesToKanji": ["*"], "appliesToKana": list(applies_to_kana),
            "related": [list(ref) for ref in related], "antonym": [list(ref) for ref in antonym],
            "field": [], "dialect": [], "misc": [], "info": [], "languageSource": [],
            "gloss": [{"lang": "eng", "gender": None, "type": None, "text": gloss}],
        }],
    }


WORDS = [
    entry("1", ["入口"], "いりぐち", "entrance", antonym=[["出口"]], related=[["玄関", "げんかん"], ["門", 2]]),
    entry("2", ["出口"], "でぐち", "exit", antonym=[["入口", "いりぐち"]]),
    entry("3", ["玄関"], "げんかん", "front door"),
    entry("4", ["門"], "もん", "gate"),
    entry("5", ["上手"], "じょうず", "skillful", antonym=[["下手", "へた・1", 1]]),
    entry("6", ["下手"], "へた", "unskillful"),
    # 읽기에만 쓰이는 뜻의 참조는 다른 읽기에는 붙지 않는다
    entry("7", ["上手"], "うわて", "upper part", related=[["上座"]], applies_to_kana=["うわて"]),
    entry("8", ["上座"], "かみざ", "seat of honour"),
    # 읽기가 다른 같은 표기. 읽기 없는 참조(入口의 門)는 사전의 첫 읽기(もん)만 가리킨다
    entry("10", ["門"], "かど", "gate of a house"),
]


@pytest.fixture
def refs_dictionary(notes, tmp_path):
    path = tmp_path / "refs-jmdict.json"
    path.write_text(json.dumps({"version": "t", "dictDate": "2026-12-14", "tags": {"n": "noun (common) (futsuumeishi)"}, "words": WORDS}), encoding="utf-8")
    load(path)
    load_kanji(KANJI_SAMPLE)
    return get_settings().dictionary_path


@pytest.fixture
def client(session, refs_dictionary):
    with TestClient(create_app(run_queue=False), backend_options=BACKEND_OPTIONS) as client:
        yield client


def kept(session):
    session.expire_all()
    return [(row.word.surface, row.surface, row.reading, row.kind, row.source)
            for row in session.scalars(select(WordOutside).order_by(WordOutside.id))]


def words(session):
    session.expire_all()
    return {word.surface: word for word in session.scalars(select(Word))}


def test_ref_rows_read_every_shape():
    rows = list(ref_rows(entry("9", ["表"], "おもて", "surface",
                               related=[["裏"], ["裏", "うら"], ["裏", 2], ["下手", "へた・1", 1]], antonym=[["裏面"]])))
    assert [(row["kind"], row["text"], row["reading"]) for row in rows] == [
        ("참조", "裏", None), ("참조", "裏", "うら"), ("참조", "裏", None), ("참조", "下手", "へた"), ("반의", "裏面", None),
    ]


def test_references_resolve_readings_and_respect_restrictions(refs_dictionary):
    with open_dictionary() as connection:
        # 반의어가 앞이다. 읽기가 없는 한자 표기는 사전의 첫 읽기로 채운다
        assert references(connection, "入口", "いりぐち") == [
            ("반의", "出口", "でぐち"), ("참조", "玄関", "げんかん"), ("참조", "門", "もん"),
        ]
        assert references(connection, "上手", "じょうず") == [("반의", "下手", "へた")]
        assert references(connection, "上手", "うわて") == [("참조", "上座", "かみざ")]
        assert references(connection, "없는말", "ない") == []
        # 단어장의 단어끼리의 짝(후보)도 같은 읽기를 본다. 門(かど)은 入口의 참조가 아니다
        found = links(connection, [(1, "入口", "いりぐち"), (2, "門", "もん"), (3, "門", "かど"), (4, "出口", "でぐち")])
        assert {word: sorted(others) for word, others in found.items()} == {1: [2, 4], 2: [1], 4: [1]}
    # 참조가 없는 옛 사본에서는 아무것도 내지 않는다
    with sqlite3.connect(refs_dictionary) as connection:
        connection.execute("DROP TABLE dict_ref")
    with open_dictionary() as connection:
        assert references(connection, "入口", "いりぐち") == []
        assert links(connection, [(1, "入口", "いりぐち"), (4, "出口", "でぐち")]) == {}


def test_new_words_keep_dictionary_rows_and_offer_wordbook_ones_as_candidates(session, notes, refs_dictionary):
    write(notes, "어휘/문.md", "出口 でぐち 출구\n")
    run_import(session, get_settings())
    write(notes, "어휘/문.md", "出口 でぐち 출구\n入口 いりぐち 입구\n")
    run_import(session, get_settings())
    # 단어장에 없는 것만 남긴다. 단어장에 있는 出口는 잇지 않고 관련어의 후보로 준다(사전이 먼저다)
    assert kept(session) == [("入口", "玄関", "げんかん", "참조", "사전"), ("入口", "門", "もん", "참조", "사전")]
    assert relations(session) == []
    found = words(session)
    # 넣기가 올린 관련어 작업에 出口가 사전의 까닭으로 든다. 함께 올린 짝이라 다시 모으면 이미 본 짝이다
    task = session.scalar(select(Task).where(Task.kind == "relate").order_by(Task.id.desc()))
    row = task.input["words"][task.target["word"].index(found["入口"].id)]
    assert [(item["surface"], item["why"]) for item in row["candidates"]][0] == ("出口", "사전")
    vocabulary = load_vocabulary(session)
    vocabulary.seen = set()
    assert find_candidates(vocabulary, found["入口"].id, set())[0] == (found["出口"].id, "사전")
    # 사전이 가리킨 단어가 보통의 넣기로 들어오면 줄은 지우되 잇지 않는다. 판단은 관련어의 후보로 에이전트가 한다
    write(notes, "어휘/문.md", "出口 でぐち 출구\n入口 いりぐち 입구\n門 もん 문\n")
    run_import(session, get_settings())
    assert kept(session) == [("入口", "玄関", "げんかん", "참조", "사전")]
    assert relations(session) == []


def test_button_on_a_dictionary_row_brings_the_word_as_a_candidate(session, client, refs_dictionary, notes):
    # 줄이 비어 있어야 "단어장에 넣기"의 넣기가 바로 돈다. 단어는 넣기 없이 넣고 사전의 줄을 남긴다
    entrance = add_word(session, "入口", "いりぐち", "입구")
    with open_dictionary() as connection:
        assert outside.from_dictionary(session, connection, [entrance]) == 3
    session.commit()
    found = words(session)
    row = session.scalar(select(WordOutside).where(WordOutside.surface == "玄関"))
    detail = client.get(f"/api/words/{found['入口'].id}").json()["outside"]["similar"]
    assert [(item["surface"], item["source"]) for item in detail] == [("玄関", "사전"), ("門", "사전")]
    assert [(item["surface"], item["source"]) for item in client.get(f"/api/words/{found['入口'].id}").json()["outside"]["opposite"]] == [("出口", "사전")]
    assert client.post(f"/api/words/{found['入口'].id}/outside/{row.id}/import").status_code == 201
    session.expire_all()
    run = import_queue.start_next(session)
    assert run is not None and run.mode == "A"
    # 사전이 가리킨 것은 잇지 않는다. 줄은 지우고, 그 넣기의 관련어 작업에 入口가 사전의 까닭으로 들어 에이전트가 정한다
    assert relations(session) == []
    task = session.scalar(select(Task).where(Task.kind == "relate", Task.run_id == run.id))
    assert [(item["surface"], item["why"]) for item in task.input["words"][0]["candidates"]] == [("入口", "사전")]
    # 그 사이 다른 길로 단어장에 들어온 단어의 줄을 누르면 넣지 않고 줄만 지운다
    gate = session.scalar(select(WordOutside).where(WordOutside.surface == "門"))
    add_word(session, "門", "もん", "문")
    session.commit()
    answer = client.post(f"/api/words/{found['入口'].id}/outside/{gate.id}/import")
    assert answer.status_code == 200 and answer.json()["linked"] is False
    assert relations(session) == []
    assert kept(session) == [("入口", "出口", "でぐち", "반의", "사전")]


def test_agent_judgment_replaces_a_dictionary_row(session, refs_dictionary):
    entrance = add_word(session, "入口", "いりぐち", "입구")
    with open_dictionary() as connection:
        outside.from_dictionary(session, connection, [entrance])
    assert outside.keep(session, entrance, "玄関", "げんかん", "동의", source="에이전트", run_id=None) == "kept"
    session.commit()
    assert kept(session)[:2] == [("入口", "出口", "でぐち", "반의", "사전"), ("入口", "玄関", "げんかん", "동의", "에이전트")]


def test_command_fills_existing_words_once(session, notes, refs_dictionary, monkeypatch, capsys):
    write(notes, "어휘/문.md", "上手 じょうず 잘함\n入口 いりぐち 입구\n")
    run_import(session, get_settings())
    session.execute(WordOutside.__table__.delete())
    session.commit()
    monkeypatch.setattr("sys.argv", ["outside"])
    outside.main()
    outside.main()
    assert sorted(kept(session)) == [
        ("上手", "下手", "へた", "반의", "사전"), ("入口", "出口", "でぐち", "반의", "사전"),
        ("入口", "玄関", "げんかん", "참조", "사전"), ("入口", "門", "もん", "참조", "사전"),
    ]
    output = capsys.readouterr().out
    assert "4줄" in output and "0줄" in output

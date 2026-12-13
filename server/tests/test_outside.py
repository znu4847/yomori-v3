"""단어장에 없는 비슷한 말·반대말(명세 "화면/v3 단어 상세"): 남기기, 단어 상세, "단어장에 넣기", 들어오면 잇기, 백필."""
import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from alembic import command
from helpers import BACKEND_OPTIONS
from test_agent_queue import clock  # noqa: F401  (fixture)
from test_import_run import notes, write  # noqa: F401  (fixture)
from test_mode_c import VOCAB, call, start, tasks
from test_relate import add_word, answer, relate_task, relations, send
from yomori import import_queue
from yomori.config import get_settings
from yomori.gateway import policy
from yomori.importer.run import run_import
from yomori.main import create_app
from yomori.models import Run, Word, WordOutside


@pytest.fixture
def client(session, notes):
    # 넣기의 줄은 시험이 직접 돌린다(`import_queue.start_next`)
    with TestClient(create_app(run_queue=False), backend_options=BACKEND_OPTIONS) as client:
        yield client


def kept(session, word=None):
    session.expire_all()
    query = select(WordOutside).order_by(WordOutside.id)
    if word is not None:
        query = query.where(WordOutside.word_id == word.id)
    return [(row.word.surface, row.surface, row.reading, row.kind, row.source) for row in session.scalars(query)]


def entrance_and_exit(session):
    entrance = add_word(session, "入口", "いりぐち", "입구")
    exit_ = add_word(session, "出口", "でぐち", "출구")
    session.commit()
    return entrance, exit_


# 관련어 작업(relate)의 others

def test_relate_keeps_others_that_are_not_in_the_wordbook(session, client):
    entrance, exit_ = entrance_and_exit(session)
    task = relate_task(session, [(entrance, [exit_])])
    # 후보였던 出口는 relations에서 판단했다(고르지 않음). others의 앞 셋만 보고, 넷째는 버린다.
    # 가타카나 읽기는 히라가나로 남긴다. 읽기가 빈 것은 넣을 수 없어 남기지 않는다
    send(client, task, answer(1, [], [
        ("出口", "でぐち", "반의"), ("玄関", "ゲンカン", "유의"), ("退出", "", "반의"), ("入場", "にゅうじょう", "유의"),
    ]))
    assert relations(session) == []
    assert kept(session) == [("入口", "玄関", "げんかん", "유의", "에이전트")]
    assert session.scalar(select(WordOutside.run_id)) == task.run_id

    # 같은 것을 다시 떠올려도 한 줄이다. 단어장에 있는 단어는 지금처럼 잇는다
    add_word(session, "入場", "にゅうじょう", "입장")
    session.commit()
    again = relate_task(session, [(entrance, [])])
    send(client, again, answer(1, [], [("玄関", "げんかん", "동의"), ("入場", "にゅうじょう", "유의")]))
    assert kept(session) == [("入口", "玄関", "げんかん", "유의", "에이전트")]
    assert relations(session) == [("入口", "入場", "유의", None, "에이전트")]


def test_word_detail_groups_them_and_hides_the_area_when_empty(session, client):
    entrance, exit_ = entrance_and_exit(session)
    assert client.get(f"/api/words/{entrance.id}").json()["outside"] == {"similar": [], "opposite": []}
    session.add_all([
        WordOutside(word_id=entrance.id, surface="玄関", reading="げんかん", kind="유의", source="에이전트"),
        WordOutside(word_id=entrance.id, surface="退出", reading="たいしゅつ", kind="반의", source="에이전트"),
        WordOutside(word_id=entrance.id, surface="ドア", reading="どあ", kind="동의", source="에이전트"),
    ])
    session.commit()
    outside = client.get(f"/api/words/{entrance.id}").json()["outside"]
    assert [(row["surface"], row["kind"], row["can_import"], row["importing"]) for row in outside["similar"]] == [
        ("玄関", "유의", True, False), ("ドア", "동의", False, False),
    ]
    assert [(row["surface"], row["reading"], row["source"]) for row in outside["opposite"]] == [("退出", "たいしゅつ", "에이전트")]
    # 다른 단어에는 보이지 않는다
    assert client.get(f"/api/words/{exit_.id}").json()["outside"] == {"similar": [], "opposite": []}


# 단어장에 넣기

def test_import_button_queues_one_line_and_the_word_links_when_it_arrives(session, client, notes):
    entrance, _ = entrance_and_exit(session)
    row = WordOutside(word_id=entrance.id, surface="玄関", reading="げんかん", kind="유의", source="에이전트")
    session.add(row)
    session.commit()
    path = f"/api/words/{entrance.id}/outside/{row.id}/import"
    response = client.post(path)
    assert response.status_code == 201
    body = response.json()
    run = session.get(Run, body["id"])
    # 어휘 노트 한 줄(표기, 읽기). 방식은 워크플로 + 에이전트(어휘는 단어 에이전트, C)다
    assert (body["status"], run.format, run.mode, run.note, run.note_text, run.format_decided_by) == (
        "queued", "vocab", "C", "玄関.md", "玄関 げんかん\n", "person",
    )
    detail = client.get(f"/api/words/{entrance.id}").json()["outside"]["similar"]
    assert detail[0]["importing"] is True
    # 넣는 중에 다시 눌러도 새 넣기를 만들지 않는다
    again = client.post(path)
    assert (again.status_code, again.json()["id"]) == (200, run.id)
    assert session.scalar(select(text("count(*)")).select_from(Run)) == 1

    # 넣기가 그 단어를 단어장에 넣으면 남긴 줄은 관련어로 이어지고 사라진다
    started = import_queue.start_next(session)
    assert started.id == run.id
    assert relations(session) == [("入口", "玄関", "유의", None, "에이전트")]
    assert kept(session) == []
    assert client.get(f"/api/words/{entrance.id}").json()["outside"] == {"similar": [], "opposite": []}


def test_import_button_refuses_kana_words_and_links_words_already_in(session, client):
    entrance, _ = entrance_and_exit(session)
    kana = WordOutside(word_id=entrance.id, surface="ドア", reading="どあ", kind="유의", source="에이전트")
    arrived = WordOutside(word_id=entrance.id, surface="玄関", reading="げんかん", kind="유의", source="에이전트")
    session.add_all([kana, arrived])
    session.commit()
    refused = client.post(f"/api/words/{entrance.id}/outside/{kana.id}/import")
    assert (refused.status_code, refused.json()["code"]) == (422, "no_kanji")
    # 다른 단어의 주소로는 찾지 못한다
    assert client.post(f"/api/words/{entrance.id + 99}/outside/{kana.id}/import").status_code == 404
    # 그 사이 다른 길로 단어장에 들어온 단어는 넣지 않고 바로 잇는다
    add_word(session, "玄関", "げんかん", "현관")
    session.commit()
    linked = client.post(f"/api/words/{entrance.id}/outside/{arrived.id}/import")
    assert linked.status_code == 200 and linked.json()["linked"] is True
    assert relations(session) == [("入口", "玄関", "유의", None, "에이전트")]
    assert kept(session) == [("入口", "ドア", "どあ", "유의", "에이전트")]
    assert session.scalar(select(text("count(*)")).select_from(Run)) == 0


def test_any_import_that_brings_the_word_links_it(session, notes):
    entrance, _ = entrance_and_exit(session)
    session.add(WordOutside(word_id=entrance.id, surface="玄関", reading="げんかん", kind="반의", source="에이전트"))
    session.commit()
    # 읽기가 다른 같은 표기는 다른 단어라 잇지 않는다
    write(notes, "어휘/집.md", "玄関 げんかい 현관\n")
    run_import(session, get_settings())
    assert relations(session) == [] and len(kept(session)) == 1
    write(notes, "어휘/집.md", "玄関 げんかん 현관\n")
    run_import(session, get_settings())
    assert relations(session) == [("入口", "玄関", "반의", None, "에이전트")]
    assert kept(session) == []


def test_gateway_lets_the_button_through_and_counts_it_as_a_start():
    path = "/api/words/12/outside/3/import"
    assert policy.allowed("POST", path) and policy.starts_import("POST", path)
    assert not policy.allowed("POST", "/api/words/12/outside/3") and not policy.allowed("DELETE", path)


# 에이전트의 도구(카드당 에이전트, 단어 에이전트)

@pytest.fixture
def vocab(session, notes):
    write(notes, "어휘/시험.md", VOCAB)
    return run_import(session, get_settings(), mode="C")


def test_word_agent_leaves_other_words_with_add_other(session, vocab, client):
    batch = start(session, tasks(session, "word_agent", vocab)[0])
    words = {word.surface: word for word in session.scalars(select(Word))}

    def other(word, surface, reading, kind="유의"):
        return call(client, "add_other", batch, word_id=words[word].id, surface=surface, reading=reading, kind=kind).json()

    assert other("出発", "出立", "シュッタツ")["result"] == {"action": "kept"}
    # 단어장에 있는 단어는 잇는다(明日는 다른 묶음이지만 단어장의 단어다)
    assert other("出発", "明日", "あした", "반의")["result"] == {"action": "linked"}
    assert relations(session) == [("出発", "明日", "반의", None, "에이전트")]
    for refused, said in (
        (other("出発", "出立", "しゅったつ"), "이미 남긴"),
        (other("出発", "出発", "しゅっぱつ"), "그 단어 자신"),
        (other("出発", "発車", "発しゃ"), "가나로만"),
        (other("出発", "発車", "はっしゃ", kind="비슷"), "kind는"),
        (other("明日", "明朝", "みょうちょう"), "묶음에 든 단어가 아니다"),
    ):
        assert refused["ok"] is False and said in refused["message"]
    assert other("出発", "発車", "はっしゃ")["ok"] and other("出発", "旅立ち", "たびだち")["ok"]
    # 단어마다 넣기 하나에 셋까지 남긴다
    limited = other("出発", "門出", "かどで")
    assert limited["ok"] is False and "셋까지" in limited["message"]
    assert kept(session, words["出発"]) == [
        ("出発", "出立", "しゅったつ", "유의", "에이전트"), ("出発", "発車", "はっしゃ", "유의", "에이전트"),
        ("出発", "旅立ち", "たびだち", "유의", "에이전트"),
    ]
    assert {row.run_id for row in session.scalars(select(WordOutside))} == {vocab.id}


# 백필: 이미 끝난 관련어 작업의 others

def test_migration_backfills_others_from_finished_relate_tasks(database):
    config, engine = database
    command.downgrade(config, "0028")
    task = ("INSERT INTO task (kind, input, target, output, status, origin, run_id, mode, attempts, created_at, "
            "finished_at) VALUES ('relate', '{}', :target, :output, :status, '넣기', NULL, 'v2', 0, "
            "'2026-12-14 00:00:00', '2026-12-14 01:00:00')")
    with engine.begin() as connection:
        for word_id, surface, reading in ((1, "入口", "いりぐち"), (2, "出口", "でぐち"), (3, "入場", "にゅうじょう")):
            connection.execute(text(
                "INSERT INTO word (id, surface, reading, source, agent_done, edited, needs_review, created_at, "
                "updated_at) VALUES (:id, :surface, :reading, '책', 0, 0, 0, '2026-12-14 00:00:00', "
                "'2026-12-14 00:00:00')"
            ), {"id": word_id, "surface": surface, "reading": reading})
        output = {"words": [
            {"ref": 1, "relations": [], "others": [
                {"surface": "玄関", "reading": "ゲンカン", "kind": "유의"},  # 남긴다(히라가나로)
                {"surface": "入場", "reading": "にゅうじょう", "kind": "유의"},  # 단어장에 있어 그때 이었다
                {"surface": "退出", "reading": "たいしゅつ", "kind": "반의"},
                {"surface": "門", "reading": "もん", "kind": "유의"},  # 넷째는 받지 않았다
            ]},
            {"ref": 2, "relations": [], "others": [{"surface": "退出", "reading": "", "kind": "동의"}]},
            {"ref": 3, "relations": [], "others": "모양이 틀렸다"},
        ]}
        values = {"target": json.dumps({"word": [1, 2, 99]}), "output": json.dumps(output, ensure_ascii=False)}
        connection.execute(text(task), {**values, "status": "끝남"})
        # 끝나지 않은 작업의 출력은 보지 않는다
        connection.execute(text(task), {**values, "status": "실패"})
    command.upgrade(config, "head")
    with engine.connect() as connection:
        rows = connection.execute(text(
            "SELECT word_id, surface, reading, kind, source, created_at FROM word_outside ORDER BY id"
        )).all()
    assert [tuple(row[:5]) for row in rows] == [
        (1, "玄関", "げんかん", "유의", "에이전트"), (1, "退出", "たいしゅつ", "반의", "에이전트"),
    ]
    assert rows[0][5].startswith("2026-12-14 01:00:00")
    command.downgrade(config, "0028")
    with engine.connect() as connection:
        assert "word_outside" not in [row[0] for row in connection.execute(text(
            "SELECT name FROM sqlite_master WHERE type = 'table'"))]

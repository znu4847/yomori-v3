"""v3 노트 넣기: 화면에서 넣은 노트의 형식 판별, 줄, 목록과 워크플로 요약, 대기 취소."""

import threading
import time

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from helpers import BACKEND_OPTIONS
from test_import_run import notes, write  # noqa: F401  (fixture)
from yomori import import_queue, note_format
from yomori.api.imports import import_lock
from yomori.config import get_settings
from yomori.db import utc_now
from yomori.importer.parse import read_notes
from yomori.importer.run import run_import
from yomori.importer.tasks import close_finished_runs
from yomori.main import create_app
from yomori.models import Run, Task

CARD = "## 明 밝을 명\n0001\n### 음독\n説明 せつめい 설명\n### 훈독\n明かり あかり 불빛\n### 음\nめい\n### 훈\n明かり あかり\n"
CARD_2 = "## 説 말씀 설\n0002\n### 음독\n説明 せつめい 해설\n### 음\nせつ\n"
VOCAB = "疾っくに とっくに 벌써\n勘案 かんあん 감안\n"
EXPRESSION = "## 〜にとって\n뜻: ~에게 있어서\n"
# 일본어로 쓴 일기. 일본어가 있어 판별기까지 간다(가나도 한자도 없는 글은 그 앞에서 거절한다)
DIARY = "今日は雨が降った。\n昼ごはんはおにぎりだった。\n"


def probs(**values):
    return {name: values.get(name, 0.0) for name in note_format.CHOICES}


@pytest.fixture
def judged(monkeypatch):
    """가짜 판별기. `judged.answer`를 돌려주고 받은 글을 적어 둔다."""
    class Fake:
        answer = None
        seen: list[str] = []

        def __call__(self, text):
            self.seen.append(text)
            return self.answer

    fake = Fake()
    fake.seen = []
    monkeypatch.setattr(note_format, "classifier", fake)
    return fake


@pytest.fixture
def client(session, notes, judged):
    with TestClient(create_app(run_queue=False), backend_options=BACKEND_OPTIONS) as client:
        yield client


@pytest.fixture(autouse=True)
def no_drafts():
    from yomori.api import notes as notes_api

    import_queue.drafts.clear()
    notes_api.answered.clear()
    yield
    import_queue.drafts.clear()
    notes_api.answered.clear()


def put_file(client, name, body, mode=None):
    return client.post(
        "/api/imports/note", files={"file": (name, body.encode("utf-8") if isinstance(body, str) else body)},
        data={} if mode is None else {"mode": mode},
    )


def choose(client, draft, format, mode=None):
    body = {"format": format} | ({"mode": mode} if mode else {})
    return client.post(f"/api/imports/note/{draft}/format", json=body)


def runs(session):
    session.expire_all()
    return session.scalars(select(Run).order_by(Run.id)).all()


def finish(session, run, kinds=None):
    """그 넣기의 작업을 끝낸다. `kinds`를 주면 그 종류만."""
    for task in session.scalars(select(Task).where(Task.run_id == run.id)):
        if kinds is None or task.kind in kinds:
            task.status, task.finished_at = "끝남", utc_now()
    session.flush()
    close_finished_runs(session)
    session.commit()


def queue_two(client, judged):
    judged.answer = probs(kanji_card=0.99)
    first = put_file(client, "0001.md", CARD).json()
    second = put_file(client, "0002.md", CARD_2).json()
    return first, second


@pytest.fixture
def decided(monkeypatch):
    monkeypatch.setenv("YOMORI_FORMAT_THRESHOLD", "0.8")


# 형식 판별

def test_without_threshold_it_always_asks_and_registers_nothing(session, client, judged):
    judged.answer = probs(kanji_card=0.99)
    response = put_file(client, "0001.md", CARD)
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ask" and body["probabilities"] == probs(kanji_card=0.99) and body["draft"]
    assert judged.seen == [CARD]
    assert runs(session) == []
    assert client.get("/api/imports").json() == {"items": []}


def test_without_threshold_not_study_is_not_refused(session, client, judged):
    judged.answer = probs(not_study=0.99)
    response = client.post("/api/imports/note", data={"text": DIARY})
    assert response.status_code == 200 and response.json()["status"] == "ask"


def test_no_answer_from_the_classifier_asks_without_probabilities(session, client, judged, decided):
    judged.answer = None
    response = put_file(client, "0001.md", CARD)
    assert response.status_code == 200
    assert response.json()["probabilities"] is None and response.json()["status"] == "ask"


def test_a_broken_classifier_asks_without_probabilities(session, client, monkeypatch, decided):
    def broken(_text):
        raise TimeoutError
    monkeypatch.setattr(note_format, "classifier", broken)
    response = put_file(client, "0001.md", CARD)
    assert response.status_code == 200 and response.json()["probabilities"] is None


def test_chosen_format_registers_once(session, client, judged):
    judged.answer = probs(kanji_card=0.6, vocab=0.4)
    draft = put_file(client, "0001.md", CARD, mode="A").json()["draft"]
    first = choose(client, draft, "kanji_card")
    assert first.status_code == 201
    assert first.json() == {"id": first.json()["id"], "status": "queued", "position": 1, "format": "kanji_card"}
    again = choose(client, draft, "kanji_card")
    assert again.status_code == 200 and again.json()["id"] == first.json()["id"]
    run, = runs(session)
    assert (run.source, run.note, run.format, run.mode, run.queue, run.started_at) == (
        "file", "0001.md", "kanji_card", "A", "queued", None,
    )
    assert run.probabilities == probs(kanji_card=0.6, vocab=0.4) and run.note_words == 2


def test_choosing_twice_at_once_makes_one_workflow(session, client, judged):
    judged.answer = None
    draft = put_file(client, "0001.md", CARD).json()["draft"]
    answers = []
    threads = [threading.Thread(target=lambda: answers.append(choose(client, draft, "kanji_card"))) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(response.status_code for response in answers) == [200, 200, 200, 201]
    assert len({response.json()["id"] for response in answers}) == 1
    assert len(runs(session)) == 1


def test_unknown_or_old_draft_is_404_and_bad_format_is_400(session, client, judged, monkeypatch):
    assert choose(client, "nothing", "vocab").status_code == 404
    judged.answer = None
    draft = put_file(client, "0001.md", CARD).json()["draft"]
    assert choose(client, draft, "grammar").json()["code"] == "bad_format"
    assert choose(client, draft, "kanji_card", mode="D").json()["code"] == "bad_mode"
    import_queue.drafts[draft].created -= import_queue.DRAFT_SECONDS + 1
    assert choose(client, draft, "kanji_card").status_code == 404
    assert runs(session) == []


def test_over_threshold_reads_with_that_format(session, client, judged, decided):
    judged.answer = probs(vocab=0.9, kanji_card=0.1)
    response = client.post("/api/imports/note", data={"text": VOCAB})
    assert response.status_code == 201
    assert response.json()["format"] == "vocab" and response.json()["position"] == 1
    run, = runs(session)
    assert (run.source, run.note, run.note_words, run.mode) == ("paste", "붙여넣은 글", 2, "v2")


def test_threshold_must_be_passed_not_met(session, client, judged, decided):
    judged.answer = probs(vocab=0.8, kanji_card=0.2)
    assert client.post("/api/imports/note", data={"text": VOCAB}).json()["status"] == "ask"


def test_not_study_over_threshold_is_refused_with_reason(session, client, judged, decided):
    judged.answer = probs(not_study=0.95, vocab=0.05)
    response = client.post("/api/imports/note", data={"text": DIARY})
    assert response.status_code == 422 and response.json()["code"] == "not_study_note"
    assert "95%" in response.json()["message"]
    assert runs(session) == [] and import_queue.drafts == {}


def test_no_items_in_the_chosen_format_is_refused_and_the_draft_stays(session, client, judged):
    judged.answer = None
    draft = client.post("/api/imports/note", data={"text": VOCAB}).json()["draft"]
    response = choose(client, draft, "kanji_card")
    assert response.status_code == 422 and response.json()["code"] == "no_items"
    assert runs(session) == []
    assert choose(client, draft, "vocab").status_code == 201


def test_no_items_in_the_decided_format_is_refused(session, client, judged, decided):
    judged.answer = probs(expression=0.9)
    response = client.post("/api/imports/note", data={"text": VOCAB})
    assert response.status_code == 422 and response.json()["code"] == "no_items"
    assert runs(session) == []


# 학습 노트가 아닌 입력. 명세 "v3 워크플로"의 "학습 노트가 아닌 입력은 넣지 않는다"

@pytest.mark.parametrize("text", [
    "오늘은 비가 와서 하루 종일 집에 있었다.\n",
    "I stayed home all day because it rained.\n",
    "\n---\n***\n!!! ??? ...\n",
    "학교 학꾜 학교\n사과 사과 사과\n",
])
def test_text_without_japanese_is_refused_before_the_classifier(session, client, judged, decided, text):
    judged.answer = probs(vocab=0.99)
    response = client.post("/api/imports/note", data={"text": text})
    assert response.status_code == 422
    assert response.json() == {"code": "no_japanese", "message": "일본어(가나나 한자)가 없는 글입니다"}
    assert judged.seen == [] and runs(session) == [] and import_queue.drafts == {}


@pytest.mark.parametrize("text", [
    # 일본어 문장을 띄어 쓴 줄: 단어 줄처럼 읽혀도 문장 부호가 있다
    "今日は いい 天気です。\n明日も きっと 晴れるでしょう！\n",
    # 표기 자리에 일본어가 없다(읽기만 가나)
    "apple りんご 사과\ndog いぬ 개\n",
])
def test_lines_read_as_words_but_not_in_word_form_are_refused(session, client, judged, decided, text):
    judged.answer = probs(vocab=0.99)
    response = client.post("/api/imports/note", data={"text": text})
    assert response.status_code == 422 and response.json()["code"] == "not_word_lines"
    assert runs(session) == []


def test_japanese_prose_has_no_items_even_if_the_classifier_says_vocab(session, client, judged, decided):
    judged.answer = probs(vocab=0.95)
    text = "駅を出ると、雪はもうやんでいた。\n彼女は手袋を外して、冷たい手すりにそっと触れた。\n"
    response = client.post("/api/imports/note", data={"text": text})
    assert response.status_code == 422 and response.json()["code"] == "no_items"
    assert runs(session) == []


def test_kanji_only_chinese_goes_to_the_classifier_and_then_the_person(session, client, judged, decided):
    # 한자만 있는 글은 일본어와 글자가 겹친다. 판별기가 가리고, 가르지 못하면 사람에게 묻는다. 고른 형식으로 읽히지 않으면 넣지 않는다
    text = "學而時習之不亦說乎\n有朋自遠方來不亦樂乎\n"
    judged.answer = probs(not_study=0.6, expression=0.4)
    response = client.post("/api/imports/note", data={"text": text})
    assert judged.seen == [text] and response.json()["status"] == "ask"
    response = choose(client, response.json()["draft"], "vocab")
    assert response.status_code == 422 and response.json()["code"] == "no_items"
    assert runs(session) == []


def test_chosen_format_is_also_checked_for_word_form(session, client, judged):
    judged.answer = None
    draft = client.post("/api/imports/note", data={"text": "apple りんご 사과\n"}).json()["draft"]
    response = choose(client, draft, "vocab")
    assert response.status_code == 422 and response.json()["code"] == "not_word_lines"
    assert runs(session) == []


def test_sentences_mixed_with_word_lines_are_taken_for_the_word_lines(session, client, judged, decided):
    judged.answer = probs(vocab=0.84, not_study=0.16)
    text = "昨日は図書館で本を読みました。\n急きょ きゅうきょ 급히\n勘案 かんあん 감안\n友達に聞いてみます。\n"
    response = client.post("/api/imports/note", data={"text": text})
    assert response.status_code == 201
    run, = runs(session)
    assert run.note_words == 2


@pytest.mark.parametrize("text", [
    "勘案 かんあん 考え合わせること\n",  # 일본어 풀이
    "説明 せつめい 說明\n",  # 한자어로 적은 뜻
    "珈琲 コーヒー コーヒー\n",  # 가타카나 뜻
    "勘案 かんあん （考えること）\n",
])
def test_meanings_written_in_japanese_are_still_in_word_form(session, client, judged, decided, text):
    judged.answer = probs(vocab=0.99)
    assert client.post("/api/imports/note", data={"text": text}).status_code == 201


def test_half_width_katakana_counts_as_japanese(session, client, judged, decided):
    judged.answer = probs(not_study=0.99)
    response = client.post("/api/imports/note", data={"text": "ｺｰﾋｰ 커피\n"})
    assert response.json()["code"] == "not_study_note" and judged.seen != []


def test_kana_only_words_are_still_in_word_form(session, client, judged, decided):
    # 표기에 한자가 없는 단어는 넣을 때 빠지지만(명세 "1. 읽기") 일본어 단어 줄이다. 거절하지 않고 넣기를 만든다
    judged.answer = probs(vocab=0.99)
    response = client.post("/api/imports/note", data={"text": "とっくに とっくに 벌써\n"})
    assert response.status_code == 201


@pytest.mark.parametrize(("name", "body", "code"), [
    ("0001.pdf", CARD, "bad_file"),
    ("0001", CARD, "bad_file"),
    (".md", CARD, "bad_file"),
    ("0001.md", "明".encode("shift_jis") + b"\x82\xa0", "bad_file"),
    ("0001.md", " \n\t　\n", "empty"),
])
def test_bad_files_are_refused(session, client, judged, name, body, code):
    judged.answer = probs(kanji_card=1.0)
    response = put_file(client, name, body)
    assert response.status_code == 400 and response.json()["code"] == code
    assert runs(session) == [] and judged.seen == []


def test_text_and_mode_are_checked(session, client, judged):
    assert client.post("/api/imports/note", data={"text": "  \n"}).json()["code"] == "empty"
    assert client.post("/api/imports/note", data={}).json()["code"] == "empty"
    both = client.post("/api/imports/note", data={"text": VOCAB}, files={"file": ("0001.md", CARD.encode())})
    assert both.json()["code"] == "bad_file"
    assert client.post("/api/imports/note", data={"text": VOCAB, "mode": "D"}).json()["code"] == "bad_mode"
    assert runs(session) == []


def test_mode_b_is_only_for_kanji_cards(session, client, judged, decided):
    judged.answer = probs(vocab=0.95)
    response = client.post("/api/imports/note", data={"text": VOCAB, "mode": "B"})
    assert response.status_code == 400 and response.json()["code"] == "mode_not_allowed"
    judged.answer = None
    draft = client.post("/api/imports/note", data={"text": EXPRESSION, "mode": "B"}).json()["draft"]
    assert choose(client, draft, "expression").json()["code"] == "mode_not_allowed"
    assert choose(client, draft, "expression", mode="A").status_code == 201
    judged.answer = probs(kanji_card=0.95)
    assert put_file(client, "0001.md", CARD, mode="B").status_code == 201
    assert [run.mode for run in runs(session)] == ["A", "B"]


def test_mode_c_is_only_for_word_notes(session, client, judged, decided):
    # C(단어 에이전트)는 어휘와 표현 노트 전용이다. 한자 카드를 C로 직접 넣으면 거절한다. card_agent로 넘기지 않는다
    judged.answer = probs(kanji_card=0.95)
    response = put_file(client, "0001.md", CARD, mode="C")
    assert response.status_code == 400 and response.json()["code"] == "mode_not_allowed"
    judged.answer = None
    draft = client.post("/api/imports/note", data={"text": VOCAB, "mode": "C"}).json()["draft"]
    assert choose(client, draft, "kanji_card").json()["code"] == "mode_not_allowed"
    assert choose(client, draft, "vocab").status_code == 201
    judged.answer = probs(expression=0.95)
    assert client.post("/api/imports/note", data={"text": EXPRESSION, "mode": "C"}).status_code == 201
    assert [(run.mode, run.format) for run in runs(session)] == [("C", "vocab"), ("C", "expression")]


def test_agent_becomes_the_workflow_of_the_format(session, client, judged, decided):
    # 넣는 사람은 "에이전트"만 고른다(요청의 agent). 형식이 정해지면 서버의 표가 워크플로를 정하고,
    # 넣기에는 정해진 워크플로(B나 C)를 적는다. agent로 남는 넣기는 없다
    judged.answer = probs(vocab=0.95)
    response = client.post("/api/imports/note", data={"text": VOCAB, "mode": "agent"})
    assert response.status_code == 201 and response.json()["format"] == "vocab"
    # 선을 넘지 못해 사람이 형식을 고른 넣기는 형식을 고를 때 함께 정해진다. 그때까지 초안이 agent를 들고 있다
    judged.answer = None
    draft = client.post("/api/imports/note", data={"text": EXPRESSION, "mode": "agent"}).json()["draft"]
    assert import_queue.drafts[draft].mode == "agent"
    assert choose(client, draft, "expression").status_code == 201
    # 에이전트로 만든 초안이라도 형식을 고르며 맞지 않는 워크플로를 직접 보내면 거절한다(카드에 C)
    draft = client.post("/api/imports/note", data={"text": CARD, "mode": "agent"}).json()["draft"]
    assert choose(client, draft, "kanji_card", mode="C").json()["code"] == "mode_not_allowed"
    assert choose(client, draft, "vocab", mode="B").json()["code"] == "mode_not_allowed"
    # 형식을 고르면서 방식을 함께 보내도 같다
    draft = client.post("/api/imports/note", data={"text": CARD, "mode": "v2"}).json()["draft"]
    assert choose(client, draft, "kanji_card", mode="agent").status_code == 201
    judged.answer = probs(kanji_card=0.95)
    assert put_file(client, "0002.md", CARD.replace("明", "暗"), mode="agent").status_code == 201
    assert [(run.mode, run.format, run.format_decided_by) for run in runs(session)] == [
        ("C", "vocab", "auto"), ("C", "expression", "person"), ("B", "kanji_card", "person"), ("B", "kanji_card", "auto"),
    ]
    listed = [client.get(f"/api/imports/{run.id}/workflow").json() for run in runs(session)]
    assert [item["mode"] for item in listed] == ["C", "C", "B", "B"]
    assert [[agent["kind"] for agent in item["route"]["agents"]] for item in listed] == [
        ["kanji_agent", "word_agent"], ["kanji_agent", "word_agent"], ["card_agent"], ["card_agent"],
    ]
    # 줄에서 기다리는 넣기는 아직 올린 작업이 없다. 수를 주지 않는다
    assert {agent["count"] for item in listed for agent in item["route"]["agents"]} == {None}
    # 줄의 차례가 오면 그 형식의 길로 작업을 올린다
    started = import_queue.start_next(session)
    kinds = set(session.scalars(select(Task.kind).where(Task.run_id == started.id)))
    assert (started.mode, started.format) == ("C", "vocab")
    assert {"kanji_agent", "word_agent"} <= kinds
    assert kinds.isdisjoint({"check_words", "reading_type", "relate", "example", "kanji_meaning", "card_agent"})
    route = client.get(f"/api/imports/{started.id}/workflow").json()["route"]
    assert [agent["count"] for agent in route["agents"]] == [3, 1]
    assert {task.mode for task in session.scalars(select(Task).where(Task.run_id == started.id))} == {"C"}


# 줄

def test_second_note_waits_and_starts_after_examples_finish(session, client, judged):
    judged.answer = probs(kanji_card=0.99)
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("YOMORI_FORMAT_THRESHOLD", "0.5")
        first, second = queue_two(client, judged)
    assert (first["position"], second["position"]) == (1, 2)
    started = import_queue.start_next(session)
    assert started.id == first["id"] and started.queue == "started" and started.started_at is not None
    assert started.report is not None and "error" not in started.report
    assert import_queue.start_next(session) is None
    items = {item["id"]: item for item in client.get("/api/imports").json()["items"]}
    assert items[second["id"]]["status"] == "queued" and items[second["id"]]["position"] == 1
    assert items[first["id"]]["status"] == "running"

    # 예문이 아닌 작업이 끝나 실행 기록의 finished_at이 차도 예문이 남아 있으면 다음 것은 시작하지 않는다
    kinds = set(session.scalars(select(Task.kind).where(Task.run_id == started.id)))
    assert "example" in kinds
    finish(session, started, kinds - {"example"})
    session.refresh(started)
    assert started.finished_at is not None
    assert import_queue.start_next(session) is None
    assert client.get(f"/api/imports/{first['id']}/workflow").json()["status"] == "running"

    finish(session, started)
    assert import_queue.start_next(session).id == second["id"]
    assert client.get(f"/api/imports/{first['id']}/workflow").json()["status"] == "done"


def test_uploaded_note_stays_in_the_notes_folder_and_is_not_gone_later(session, client, judged, notes, decided):
    judged.answer = probs(kanji_card=0.99)
    run_id = put_file(client, "明 카드.txt", CARD).json()["id"]
    judged.answer = probs(vocab=0.99)
    paste_id = client.post("/api/imports/note", data={"text": VOCAB}).json()["id"]
    run = import_queue.start_next(session)
    assert run.id == run_id and run.report["unreadable"] == [] and run.report["counts"]["word"]["created"] == 2
    assert (notes / ".uploads" / "카드" / "明 카드.md").read_text(encoding="utf-8") == CARD
    finish(session, run)
    assert import_queue.start_next(session).id == paste_id
    assert (notes / ".uploads" / "어휘" / f"붙여넣은 글 {paste_id}.md").read_text(encoding="utf-8") == VOCAB
    finish(session, session.get(Run, paste_id))

    # 노트 폴더의 다음 넣기(Mac의 명령)도 화면에서 넣은 노트를 읽는다. 사라진 단어로 잡히지 않는다
    write(notes, "0002.md", CARD_2)
    folder = run_import(session, get_settings())
    assert folder.report["gone"] == [] and folder.report["unreadable"] == []
    # 明 카드와 올린 단어(明かり, 疾っくに, 勘案)는 그대로다. 説明만 새 카드(説)에도 적혀 바뀐다
    assert folder.report["counts"]["kanji"] == {"created": 0, "updated": 1, "skipped": 1}
    assert folder.report["counts"]["word"] == {"created": 0, "updated": 1, "skipped": 3}
    read = read_notes(notes)
    assert [card.char for card in read.cards] == ["説", "明"]
    assert {word.surface for note in read.vocabulary for word in note.words} == {"疾っくに", "勘案"}


def test_cancel_only_while_waiting(session, client, judged):
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("YOMORI_FORMAT_THRESHOLD", "0.5")
        first, second = queue_two(client, judged)
    assert client.post(f"/api/imports/{second['id']}/cancel").json() == {"id": second["id"], "status": "canceled"}
    assert client.post(f"/api/imports/{second['id']}/cancel").status_code == 409
    assert client.post("/api/imports/999/cancel").status_code == 404
    import_queue.start_next(session)
    assert client.post(f"/api/imports/{first['id']}/cancel").status_code == 409
    finish(session, session.get(Run, first["id"]))
    assert import_queue.start_next(session) is None
    item = next(item for item in client.get("/api/imports").json()["items"] if item["id"] == second["id"])
    assert (item["status"], item["position"], item["started_at"]) == ("canceled", None, None)


def test_error_does_not_block_the_queue(session, client, judged, monkeypatch):
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("YOMORI_FORMAT_THRESHOLD", "0.5")
        first, second = queue_two(client, judged)
    calls = []

    def broken(session, settings, mode="v2", *, run=None, **_):
        calls.append(run.id)
        raise RuntimeError("사전을 읽지 못했다\n둘째 줄")
    monkeypatch.setattr(import_queue, "run_import", broken)
    assert import_queue.start_next(session).id == first["id"]
    assert import_queue.start_next(session).id == second["id"]
    assert import_queue.start_next(session) is None
    assert calls == [first["id"], second["id"]]
    item = client.get(f"/api/imports/{first['id']}/workflow").json()
    assert (item["status"], item["error"], item["elapsed_s"], item["result"]) == ("error", "사전을 읽지 못했다", None, None)


def test_the_runner_starts_the_next_one_by_itself(session, notes, judged, decided):
    judged.answer = probs(kanji_card=0.99)
    with TestClient(create_app(), backend_options=BACKEND_OPTIONS) as client:
        run_id = put_file(client, "0001.md", CARD).json()["id"]
        deadline = time.monotonic() + 10
        while client.get(f"/api/imports/{run_id}/workflow").json()["status"] == "queued":
            assert time.monotonic() < deadline
            time.sleep(0.05)
        assert client.get(f"/api/imports/{run_id}/workflow").json()["status"] == "running"


def test_queue_survives_a_restart(session, notes, judged, decided):
    judged.answer = probs(kanji_card=0.99)
    with TestClient(create_app(run_queue=False), backend_options=BACKEND_OPTIONS) as client:
        run_id = put_file(client, "0001.md", CARD).json()["id"]
    # 시작한 뒤 넣기를 마치기 전에 멈춘 것은 다시 뜰 때 오류로 둔다
    stuck = Run(source="paste", note="붙여넣은 글", format="vocab", note_text=VOCAB, queue="started", queued_at=utc_now())
    session.add(stuck)
    session.commit()
    with TestClient(create_app(), backend_options=BACKEND_OPTIONS) as client:
        deadline = time.monotonic() + 10
        while client.get(f"/api/imports/{run_id}/workflow").json()["status"] == "queued":
            assert time.monotonic() < deadline
            time.sleep(0.05)
        assert client.get(f"/api/imports/{stuck.id}/workflow").json()["error"] == import_queue.INTERRUPTED


def test_two_starters_at_once_start_one(session, client, judged, database):
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("YOMORI_FORMAT_THRESHOLD", "0.5")
        queue_two(client, judged)
    started = []
    barrier = threading.Barrier(4)

    def start():
        with Session(database[1]) as own:
            barrier.wait()
            run = import_queue.start_next(own)
            if run is not None:
                started.append(run.id)
    threads = [threading.Thread(target=start) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(started) == 1
    assert [run.queue for run in runs(session)] == ["started", "queued"]


def test_start_waits_while_another_import_holds_the_lock(session, client, judged, decided):
    judged.answer = probs(kanji_card=0.99)
    run_id = put_file(client, "0001.md", CARD).json()["id"]
    with import_lock:
        assert import_queue.start_next(session) is None
    assert session.get(Run, run_id).queue == "queued"
    assert import_queue.start_next(session).id == run_id


def test_folder_import_stays_409_and_the_queue_waits_for_it(session, client, judged, notes, decided):
    judged.answer = probs(kanji_card=0.99)
    write(notes, "0002.md", CARD_2)
    # 줄에 선 것이 있어도 앞 넣기의 작업이 없으면 폴더의 넣기는 지금처럼 시작한다. 줄의 것은 그것을 기다린다
    run_id = put_file(client, "0001.md", CARD).json()["id"]
    folder = client.post("/api/imports", json={"mode": "A"})
    assert folder.status_code == 200
    assert import_queue.start_next(session) is None
    assert client.post("/api/imports", json={}).status_code == 409
    finish(session, session.get(Run, folder.json()["id"]))
    assert import_queue.start_next(session).id == run_id
    response = client.post("/api/imports", json={})
    assert response.status_code == 409 and response.json()["code"] == "conflict"
    # 시작한 때의 차례로 구간을 나눈다. 늦게 시작한 줄의 것이 폴더 넣기의 구간을 0으로 만들지 않는다
    rows = {row["run_id"]: row for row in client.get("/api/experiment/runs").json()["runs"]}
    assert set(rows) == {folder.json()["id"], run_id}


# 목록과 워크플로 요약

def test_list_and_workflow_of_a_waiting_note_are_null_where_unknown(session, client, judged, decided):
    judged.answer = probs(kanji_card=0.99)
    run_id = put_file(client, "0001.md", CARD, mode="A").json()["id"]
    item, = client.get("/api/imports").json()["items"]
    assert item == {
        "id": run_id, "note": "0001.md", "source": "file", "format": "kanji_card", "mode": "A", "words": 2,
        "status": "queued", "position": 1, "step": None, "started_at": None, "elapsed_s": None, "tokens": None,
        "error": None, "excluded_count": None,
    }
    flow = client.get(f"/api/imports/{run_id}/workflow").json()
    assert flow["model"] is None and flow["result"] is None and flow["probabilities"] == probs(kanji_card=0.99)
    assert [(step["key"], step["state"], step["done"], step["total"]) for step in flow["steps"]] == [
        (key, "todo", None, None) for key in ("read", "check", "merge", "provisional", "relate", "example")
    ]
    assert client.get("/api/imports/999/workflow").status_code == 404
    # 줄에 선 것은 실험의 표와 마지막 넣기에 들지 않는다
    assert client.get("/api/experiment/runs").json()["runs"] == []
    assert client.get("/api/imports/latest").status_code == 404


def test_workflow_steps_and_result(session, client, judged, decided):
    judged.answer = probs(kanji_card=0.99)
    run_id = put_file(client, "0001.md", CARD).json()["id"]
    run = import_queue.start_next(session)
    flow = client.get(f"/api/imports/{run_id}/workflow").json()
    steps = {step["key"]: step for step in flow["steps"]}
    assert steps["read"] == {"key": "read", "label": "읽기", "state": "done", "done": None, "total": None}
    assert steps["check"]["state"] == "current" and steps["check"]["done"] == 0 and steps["check"]["total"] > 0
    assert steps["example"]["state"] == "todo"
    assert all(step["state"] != "none" or step["total"] == 0 for step in flow["steps"])
    item, = client.get("/api/imports").json()["items"]
    assert item["step"] == {"key": "check", "label": "검사", "done": 0, "total": steps["check"]["total"]}
    assert item["started_at"] is not None and item["elapsed_s"] >= 0 and item["tokens"] == 0

    finish(session, run)
    flow = client.get(f"/api/imports/{run_id}/workflow").json()
    assert flow["status"] == "done" and flow["result"] == {
        "fixes": flow["result"]["fixes"], "words_added": 2, "examples": 0, "relations": 0,
    }
    assert {step["state"] for step in flow["steps"]} <= {"done", "none"}
    assert client.get("/api/imports").json()["items"][0]["step"] is None


def test_mode_b_card_agent_counts_in_check_relate_and_example(session, client, judged, decided):
    judged.answer = probs(kanji_card=0.99)
    run_id = put_file(client, "0001.md", CARD, mode="B").json()["id"]
    run = import_queue.start_next(session)
    agents = session.scalar(select(func.count()).select_from(Task).where(Task.run_id == run.id, Task.kind == "card_agent"))
    assert agents == 1
    steps = {step["key"]: step for step in client.get(f"/api/imports/{run_id}/workflow").json()["steps"]}
    assert steps["check"]["state"] == "current"
    assert (steps["relate"]["total"], steps["example"]["total"]) == (1, 1)
    assert steps["relate"]["state"] == steps["example"]["state"] == "todo"


def test_folder_imports_are_listed(session, client, notes):
    write(notes, "0001.md", CARD)
    run_id = client.post("/api/imports", json={}).json()["id"]
    item, = client.get("/api/imports").json()["items"]
    assert (item["id"], item["source"], item["note"], item["format"], item["words"], item["position"]) == (
        run_id, "folder", None, None, 2, None,
    )
    assert item["status"] == "running"
    flow = client.get(f"/api/imports/{run_id}/workflow").json()
    assert flow["probabilities"] is None and flow["source"] == "folder"


def test_a_folder_run_without_report_is_an_error_unless_it_is_importing(session, client):
    run = Run()
    session.add(run)
    session.commit()
    item, = client.get("/api/imports").json()["items"]
    assert (item["status"], item["error"]) == ("error", "넣기가 끝나지 않고 멈췄습니다")
    with import_lock:
        assert client.get("/api/imports").json()["items"][0]["status"] == "running"


# jev

def test_key_file_and_answer_shape(tmp_path):
    key = tmp_path / "jev.env"
    assert note_format.read_key(key) is None
    assert note_format.jev("글", key) is None
    key.write_text("# 키\nexport JEV_API_KEY='abc'\n", encoding="utf-8")
    assert note_format.read_key(key) == "abc"
    answer = {"answers": {"format": {"type": "choice", "choice": "vocab", "confidence": 0.7,
                                     "probabilities": probs(vocab=0.7, kanji_card=0.3)}}}
    assert note_format.probabilities_from(answer) == probs(vocab=0.7, kanji_card=0.3)
    assert note_format.probabilities_from({"answers": {}}) is None
    assert note_format.probabilities_from({"answers": {"format": {"probabilities": {"vocab": 2}}}}) is None


def test_jev_request_shape(tmp_path, monkeypatch):
    key = tmp_path / "jev.env"
    key.write_text("JEV_API_KEY=secret\n", encoding="utf-8")
    sent = {}

    class Answer:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def read(self):
            return b'{"answers": {"format": {"probabilities": {"kanji_card": 0.9, "vocab": 0.05, "expression": 0.03, "not_study": 0.02}}}}'

    def fake_open(request, timeout):
        import json
        sent.update(url=request.full_url, auth=request.headers["Authorization"], body=json.loads(request.data), timeout=timeout)
        return Answer()
    monkeypatch.setattr(note_format.OPENER, "open", fake_open)
    assert note_format.jev(CARD, key) == probs(kanji_card=0.9, vocab=0.05, expression=0.03, not_study=0.02)
    assert sent["url"] == "https://api.typesafe.ai/v1/systemone" and sent["auth"] == "Bearer secret"
    assert sent["body"]["state"] == CARD and sent["body"]["model"] == "jev-latest"
    assert set(sent["body"]["questions"]["format"]["criteria"]) == set(note_format.CHOICES)

    def slow(request, timeout):
        raise TimeoutError
    monkeypatch.setattr(note_format.OPENER, "open", slow)
    assert note_format.jev(CARD, key) is None


# 리뷰에서 나온 것

def test_queued_run_importing_after_a_later_folder_run_is_running_and_latest(session, client, judged, notes, decided, monkeypatch):
    judged.answer = probs(kanji_card=0.99)
    write(notes, "0002.md", CARD_2)
    run_id = put_file(client, "0001.md", CARD).json()["id"]
    folder_id = client.post("/api/imports", json={}).json()["id"]
    assert folder_id > run_id
    finish(session, session.get(Run, folder_id))
    seen = {}
    real = import_queue.run_import

    def spy(session_, settings, mode="v2", *, run=None, **kwargs):
        seen["status"] = import_queue.status(session_, run)
        return real(session_, settings, mode, run=run, **kwargs)
    monkeypatch.setattr(import_queue, "run_import", spy)
    assert import_queue.start_next(session).id == run_id
    assert seen["status"] == ("running", None)
    assert client.get("/api/imports/latest").json()["id"] == run_id


def test_a_failed_note_is_taken_back_out_of_the_notes_folder(session, client, judged, notes, decided, monkeypatch):
    judged.answer = probs(kanji_card=0.99)
    write(notes, ".uploads/카드/0001.md", "예전 글")
    put_file(client, "0001.md", CARD)
    put_file(client, "0003.txt", CARD_2)

    def broken(*_args, **_kwargs):
        raise RuntimeError("멈춤")
    monkeypatch.setattr(import_queue, "run_import", broken)
    import_queue.start_next(session)
    import_queue.start_next(session)
    assert (notes / ".uploads/카드/0001.md").read_text(encoding="utf-8") == "예전 글"
    assert not (notes / ".uploads/카드/0003.md").exists()


def test_same_name_in_another_format_replaces_the_old_one(session, client, judged, notes, decided):
    write(notes, ".uploads/어휘/노트.md", VOCAB)
    judged.answer = probs(kanji_card=0.99)
    put_file(client, "노트.md", CARD)
    import_queue.start_next(session)
    assert (notes / ".uploads/카드/노트.md").is_file() and not (notes / ".uploads/어휘/노트.md").exists()


def test_recover_takes_out_the_note_of_an_interrupted_run(session, notes):
    stuck = Run(source="file", note="0001.md", format="kanji_card", note_text=CARD, queue="started", queued_at=utc_now())
    changed = Run(source="file", note="0002.md", format="kanji_card", note_text=CARD_2, queue="started", queued_at=utc_now())
    stuck.note_before = {".uploads/카드/0001.md": None, ".uploads/어휘/0001.md": None}
    changed.note_before = {".uploads/카드/0002.md": None}
    session.add_all([stuck, changed])
    session.commit()
    write(notes, ".uploads/카드/0001.md", CARD)
    write(notes, ".uploads/카드/0002.md", "그 뒤에 바뀐 글")
    import_queue.recover(session)
    assert not (notes / ".uploads/카드/0001.md").exists()
    assert (notes / ".uploads/카드/0002.md").is_file()
    assert stuck.report == changed.report == {"error": import_queue.INTERRUPTED}


@pytest.mark.parametrize("value", ["80%", "1.5", "-0.1"])
def test_a_bad_threshold_says_what_is_wrong(monkeypatch, value):
    monkeypatch.setenv("YOMORI_FORMAT_THRESHOLD", value)
    with pytest.raises(ValueError, match="YOMORI_FORMAT_THRESHOLD"):
        get_settings()


def test_jev_does_not_follow_redirects():
    assert note_format.NoRedirect().redirect_request(None, None, 302, "Found", {}, "https://elsewhere") is None

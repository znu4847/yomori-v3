"""리뷰(노트 넣기 c7799d6..95e919d)에서 재현한 것을 고친 뒤의 모양: 노트의 크기 상한, 넣다가 멈춘 넣기의 되돌리기,
같은 요청 키로 다시 보낸 노트."""

import pytest

from test_import_run import notes, write  # noqa: F401  (fixture)
from test_note_import import CARD, VOCAB, client, decided, finish, judged, no_drafts, probs, put_file, runs  # noqa: F401
from yomori import import_queue
from yomori.api import notes as notes_api
from yomori.config import get_settings
from yomori.db import utc_now
from yomori.importer.run import run_import
from yomori.models import Run

LIMIT = 256 * 1024


def test_a_big_file_is_refused_before_the_classifier(session, client, judged):
    judged.answer = None
    big = CARD + ("説明 せつめい 설명\n" * 800_000)
    assert len(big.encode("utf-8")) > 20_000_000
    response = put_file(client, "big.md", big)
    assert response.status_code == 413
    assert response.json() == {"code": "too_large", "message": "노트가 너무 크다. 256KB까지 받는다"}
    assert judged.seen == [] and runs(session) == []


def test_pasted_text_and_files_share_the_limit(session, client, judged):
    judged.answer = None
    over = CARD + "説" * ((LIMIT - len(CARD.encode("utf-8"))) // 3 + 1)
    assert LIMIT < len(over.encode("utf-8")) < LIMIT + 4
    for response in (client.post("/api/imports/note", data={"text": over}), put_file(client, "over.md", over)):
        assert response.status_code == 413 and response.json()["code"] == "too_large"
    # 1MB가 넘는 붙여넣은 글도 "받지 못했다"가 아니라 크기로 거절한다
    huge = CARD + ("説明 せつめい 설명\n" * 60_000)
    assert len(huge.encode("utf-8")) > 1024 * 1024
    assert client.post("/api/imports/note", data={"text": huge}).json()["code"] == "too_large"
    assert judged.seen == []
    # 상한까지는 받는다
    at = CARD + "\n" * (LIMIT - len(CARD.encode("utf-8")))
    assert len(at.encode("utf-8")) == LIMIT
    assert client.post("/api/imports/note", data={"text": at}).json()["status"] == "ask"
    assert put_file(client, "at.md", at).json()["status"] == "ask"


def test_limit_without_content_length(session, client, judged):
    # 길이를 알리지 않은 본문(chunked)이어도 글 칸이 넘치면 크기로 거절한다
    judged.answer = None
    boundary = "b0undary"
    body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"text\"\r\n\r\n"
            + "説" * (LIMIT // 3 + notes_api.FORM_OVERHEAD) + f"\r\n--{boundary}--\r\n").encode("utf-8")

    def chunks():
        for start in range(0, len(body), 65536):
            yield body[start:start + 65536]
    response = client.post(
        "/api/imports/note", content=chunks(), headers={"content-type": f"multipart/form-data; boundary={boundary}"},
    )
    assert response.status_code == 413 and response.json()["code"] == "too_large"


def test_the_limit_is_a_setting(session, client, judged, monkeypatch):
    judged.answer = None
    monkeypatch.setenv("YOMORI_NOTE_MAX_BYTES", "100")
    response = client.post("/api/imports/note", data={"text": CARD})
    assert response.status_code == 413
    monkeypatch.setenv("YOMORI_NOTE_MAX_BYTES", "0")
    with pytest.raises(ValueError, match="YOMORI_NOTE_MAX_BYTES"):
        get_settings()


def test_recover_brings_back_the_earlier_note_of_the_same_name(session, client, judged, notes, decided):
    judged.answer = probs(kanji_card=0.99)
    first = put_file(client, "明.md", CARD).json()["id"]
    run = import_queue.start_next(session)
    assert run.id == first and run.note_before is None
    finish(session, run)
    path = notes / ".uploads" / "카드" / "明.md"
    assert path.read_text(encoding="utf-8") == CARD
    # B: 같은 이름, 같은 글. 노트를 둔 뒤 넣기를 마치기 전에 서버가 멈췄다
    put_file(client, "明.md", CARD)
    stuck = runs(session)[-1]
    import_queue.place_note(session, get_settings().notes_dir, stuck)
    stuck.queue, stuck.started_at = "started", utc_now()
    session.commit()
    assert stuck.note_before[".uploads/카드/明.md"] == CARD
    import_queue.recover(session)
    assert path.read_text(encoding="utf-8") == CARD
    assert stuck.report == {"error": import_queue.INTERRUPTED} and stuck.note_before is None
    folder = run_import(session, get_settings())
    assert folder.report["gone"] == [] and folder.report["counts"]["word"]["created"] == 0


def test_recover_without_a_record_leaves_the_notes_alone(session, notes):
    stuck = Run(source="file", note="0001.md", format="kanji_card", note_text=CARD, queue="started",
                queued_at=utc_now(), started_at=utc_now())
    session.add(stuck)
    session.commit()
    write(notes, ".uploads/카드/0001.md", CARD)
    import_queue.recover(session)
    assert (notes / ".uploads/카드/0001.md").read_text(encoding="utf-8") == CARD


def test_same_request_key_makes_one_workflow(session, client, judged, decided):
    judged.answer = probs(kanji_card=0.99)
    first = client.post("/api/imports/note", data={"text": CARD, "request_key": "k1"})
    again = client.post("/api/imports/note", data={"text": CARD, "request_key": "k1"})
    assert (first.status_code, again.status_code) == (201, 200)
    assert again.json()["id"] == first.json()["id"] and len(runs(session)) == 1
    other = client.post("/api/imports/note", data={"text": CARD, "request_key": "k2"})
    assert other.status_code == 201 and len(runs(session)) == 2
    assert client.post("/api/imports/note", data={"text": CARD}).status_code == 201
    assert len(runs(session)) == 3
    assert client.post("/api/imports/note", data={"text": CARD, "request_key": "x" * 101}).json()["code"] == "bad_key"


def test_same_request_key_gives_the_same_draft_and_errors_are_not_kept(session, client, judged):
    judged.answer = None
    first = client.post("/api/imports/note", data={"text": VOCAB, "request_key": "k"}).json()
    again = client.post("/api/imports/note", data={"text": VOCAB, "request_key": "k"}).json()
    assert first["status"] == "ask" and again == first and len(import_queue.drafts) == 1 and len(judged.seen) == 1
    refused = client.post("/api/imports/note", data={"text": " ", "request_key": "e"})
    assert refused.json()["code"] == "empty"
    assert client.post("/api/imports/note", data={"text": VOCAB, "request_key": "e"}).json()["status"] == "ask"

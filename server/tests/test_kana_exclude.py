"""v3: 표기에 한자가 없는 단어와 표현은 넣지 않는다. 명세 "v3 워크플로"의 "1. 읽기".

노트 넣기(화면)와 노트 폴더의 넣기가 같은 규칙을 쓴다. 형식을 누가 정했는지도 실행 기록에 남는다.
"""

import pytest
from sqlalchemy import select

from test_import_run import notes, write  # noqa: F401  (fixture)
from test_note_import import client, decided, finish, judged, no_drafts, probs, put_file, runs  # noqa: F401
from yomori import import_queue, note_format
from yomori.config import get_settings
from yomori.importer.parse import written_with_kanji
from yomori.importer.run import run_import
from yomori.models import Task, Word

# 명세의 예: 어휘 다섯 줄에서 셋을 넣고 가나 단어 둘을 뺀다
FIVE = "急きょ きゅうきょ 급히\n何が何でも なにがなんでも 무슨 일이 있어도\n手際 てぎわ 솜씨\nとっくに 벌써\nうっかり 깜빡\n"
KANA_ONLY = "とっくに 벌써\nうっかり 깜빡\n"
EXPRESSIONS = "## 〜しかない\n뜻: ~할 수밖에 없다\n\n## 〜ざるを得ない\n읽기: ざるをえない\n뜻: ~하지 않을 수 없다\n"


@pytest.mark.parametrize(("surface", "kept"), [
    ("急きょ", True), ("何が何でも", True), ("手際", True), ("とっくに", False), ("うっかり", False),
    ("〜しかない", False), ("〜ざるを得ない", True), ("~しかない", False),
    # 장음 부호와 반복 부호는 한자로 세지 않는다
    ("コーヒー", False), ("ー", False), ("々", False), ("時々", True), ("〜次第", True),
    ("Tシャツ", False), ("一ヶ月", True),
])
def test_written_with_kanji(surface, kept):
    assert written_with_kanji(surface) is kept


def test_read_as_counts_before_excluding():
    reading = note_format.read_as("vocab", "어휘.md", FIVE)
    assert (reading.items, reading.words, reading.kept, reading.unreadable) == (5, 5, 3, 0)
    assert [entry["surface"] for entry in reading.excluded] == ["とっくに", "うっかり"]
    assert not reading.all_excluded
    assert note_format.read_as("vocab", "어휘.md", KANA_ONLY).all_excluded
    expressions = note_format.read_as("expression", "표현.md", EXPRESSIONS)
    assert [entry["surface"] for entry in expressions.excluded] == ["〜しかない"] and expressions.kept == 1


def test_folder_import_skips_kana_words_and_records_them_apart_from_format_errors(session, notes):
    write(notes, "어휘/다섯.md", FIVE + "한 줄뿐\n")
    write(notes, "표현/문형.md", EXPRESSIONS)
    run = run_import(session, get_settings())
    surfaces = set(session.scalars(select(Word.surface)))
    assert surfaces == {"急きょ", "何が何でも", "手際", "〜ざるを得ない"}
    assert run.report["excluded"] == [
        {"file": "어휘/다섯.md", "line": 4, "surface": "とっくに"},
        {"file": "어휘/다섯.md", "line": 5, "surface": "うっかり"},
        {"file": "표현/문형.md", "line": 1, "surface": "〜しかない"},
    ]
    # 형식 오류(읽지 못한 부분)는 따로다
    assert [row["text"] for row in run.report["unreadable"]] == ["한 줄뿐"]
    # 뺀 것은 어느 작업에도 넘기지 않는다
    for task in session.scalars(select(Task)):
        assert "とっくに" not in str(task.input) and "うっかり" not in str(task.input)
        assert "しかない" not in str(task.input)
    # 원본 노트는 그대로다
    assert (notes / "어휘" / "다섯.md").read_text(encoding="utf-8") == FIVE + "한 줄뿐\n"
    # 노트 폴더의 넣기의 워크플로도 폴더 전체의 제외를 보인다
    found = import_queue.workflow(session, run)["excluded"]
    assert found["count"] == 3 and found["surfaces"] == ["とっくに", "うっかり", "〜しかない"]
    assert import_queue.workflow(session, run)["format_decided_by"] is None


def test_already_registered_kana_words_stay(session, notes):
    session.add(Word(surface="とっくに", reading="とっくに", source="어휘 노트"))
    session.commit()
    write(notes, "어휘/시간.md", "とっくに 벌써\n手際 てぎわ 솜씨\n")
    run_import(session, get_settings())
    session.expire_all()
    assert set(session.scalars(select(Word.surface))) == {"とっくに", "手際"}


def test_screen_note_excludes_some_and_goes_on(session, client, judged, notes, decided):
    judged.answer = probs(vocab=0.99)
    run_id = put_file(client, "어휘.md", FIVE).json()["id"]
    (run,) = runs(session)
    assert run.format_decided_by == "auto"
    waiting = client.get(f"/api/imports/{run_id}/workflow").json()
    # 읽기 전에는 모른다
    assert waiting["excluded"] is None and waiting["format_decided_by"] == "auto" and waiting["format_threshold"] == 0.8
    started = import_queue.start_next(session)
    assert started.id == run_id and started.report["counts"]["word"]["created"] == 3
    body = client.get(f"/api/imports/{run_id}/workflow").json()
    assert body["excluded"] == {"count": 2, "surfaces": ["とっくに", "うっかり"], "items": 5, "kept": 3}
    assert body["ended"] is None and body["words"] == 5
    (item,) = client.get("/api/imports").json()["items"]
    assert item["excluded_count"] == 2
    # 노트는 그대로 노트 폴더에 둔다
    assert (notes / ".uploads" / "어휘" / "어휘.md").read_text(encoding="utf-8") == FIVE


def test_a_chosen_format_is_recorded_as_person(session, client, judged, notes):
    judged.answer = None
    draft = client.post("/api/imports/note", data={"text": FIVE}).json()["draft"]
    run_id = client.post(f"/api/imports/note/{draft}/format", json={"format": "vocab"}).json()["id"]
    body = client.get(f"/api/imports/{run_id}/workflow").json()
    assert body["format_decided_by"] == "person" and body["probabilities"] is None
    assert body["format_threshold"] is None


def test_all_excluded_note_is_made_and_ends_at_once_without_blocking_the_line(
    session, client, judged, notes, decided,
):
    judged.answer = probs(vocab=0.99)
    # 제외 전 수로 보므로 거절하지 않는다
    response = client.post("/api/imports/note", data={"text": KANA_ONLY})
    assert response.status_code == 201
    first = response.json()["id"]
    second = put_file(client, "다섯.md", FIVE).json()["id"]
    run = import_queue.start_next(session)
    assert run.id == first and run.finished_at is not None
    assert run.report["ended"] == import_queue.ALL_EXCLUDED
    assert session.scalars(select(Task).where(Task.run_id == first)).all() == []
    assert session.scalars(select(Word)).all() == []
    # 노트를 두지 않는다
    assert not (notes / ".uploads" / "어휘" / f"붙여넣은 글 {first}.md").exists()
    body = client.get(f"/api/imports/{first}/workflow").json()
    assert body["status"] == "done" and body["error"] is None and body["ended"] == import_queue.ALL_EXCLUDED
    assert body["excluded"] == {"count": 2, "surfaces": ["とっくに", "うっかり"], "items": 2, "kept": 0}
    assert [step["state"] for step in body["steps"]] == ["done", "none", "none", "none", "none", "none"]
    # 줄은 막지 않는다: 다음 것이 바로 시작한다
    assert import_queue.start_next(session).id == second


def test_all_excluded_keeps_format_errors_apart(session, client, judged, notes, decided):
    judged.answer = probs(vocab=0.99)
    run_id = client.post("/api/imports/note", data={"text": KANA_ONLY + "한 줄뿐\n"}).json()["id"]
    run = import_queue.start_next(session)
    assert run.id == run_id and run.report["ended"] == import_queue.ALL_EXCLUDED
    assert [row["text"] for row in run.report["unreadable"]] == ["한 줄뿐"]
    assert [row["surface"] for row in run.report["excluded"]] == ["とっくに", "うっかり"]


def test_threshold_is_the_one_used_when_deciding(session, client, judged, notes, monkeypatch):
    monkeypatch.setenv("YOMORI_FORMAT_THRESHOLD", "0.8")
    judged.answer = probs(vocab=0.85)
    run_id = put_file(client, "다섯.md", FIVE).json()["id"]
    # 뒤에 선을 바꿔도 그때의 선을 보인다
    monkeypatch.setenv("YOMORI_FORMAT_THRESHOLD", "0.9")
    body = client.get(f"/api/imports/{run_id}/workflow").json()
    assert body["format_decided_by"] == "auto" and body["format_threshold"] == 0.8


def test_a_kanji_card_never_ends_as_all_excluded(session, client, judged, notes, decided):
    judged.answer = probs(kanji_card=0.99)
    card = "## 明 밝을 명\n0001\n### 훈독\nあかり あかり 불빛\n### 음\nめい\n"
    run_id = put_file(client, "0001.md", card).json()["id"]
    run = import_queue.start_next(session)
    assert run.id == run_id and "ended" not in run.report
    assert run.report["excluded"] == [{"file": ".uploads/카드/0001.md", "line": 4, "surface": "あかり"}]
    finish(session, run)
    assert client.get(f"/api/imports/{run_id}/workflow").json()["excluded"]["count"] == 1


def test_expression_note_by_screen(session, client, judged, notes, decided):
    judged.answer = probs(expression=0.99)
    run_id = put_file(client, "문형.md", EXPRESSIONS).json()["id"]
    import_queue.start_next(session)
    body = client.get(f"/api/imports/{run_id}/workflow").json()
    assert body["excluded"] == {"count": 1, "surfaces": ["〜しかない"], "items": 2, "kept": 1}
    assert set(session.scalars(select(Word.surface))) == {"〜ざるを得ない"}

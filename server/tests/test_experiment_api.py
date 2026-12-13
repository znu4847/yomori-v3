"""v3 Task 7: 카드 파일 올리기, 넣기마다의 비교 숫자, 판정 표본과 판정."""

import unicodedata
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from helpers import BACKEND_OPTIONS
from test_import_run import notes, write  # noqa: F401  (fixture)
from yomori.db import utc_now
from yomori.main import create_app
from yomori.models import Example, Fix, Judgment, Kanji, Run, Task, ToolCall, Word, WordRelation

CARD = "## 明 밝을 명\n0001\n### 음독\n説明 せつめい 설명\n### 훈독\n明かり あかり 불빛\n### 음\nめい\n### 훈\n明かり あかり\n"


@pytest.fixture
def client(session):
    with TestClient(create_app(), backend_options=BACKEND_OPTIONS) as client:
        yield client


def upload(client, name, text, mode=None):
    data = {} if mode is None else {"mode": mode}
    return client.post("/api/imports/upload", files={"file": (name, text.encode("utf-8"))}, data=data)


# 올리기

def test_upload_without_cards_is_400_and_saves_nothing(session, notes, client):
    response = upload(client, "0009.md", "카드가 아닌 글\n그냥 메모\n", "A")
    assert response.status_code == 400 and response.json()["code"] == "no_cards"
    assert list(notes.iterdir()) == []
    assert session.scalars(select(Run)).first() is None


def test_upload_starts_import_with_mode(session, notes, client):
    response = upload(client, "0001.md", CARD, "A")
    assert response.status_code == 200
    body = response.json()
    assert body["queued_tasks"] > 0
    assert (notes / "0001.md").read_text(encoding="utf-8") == CARD
    run = session.get(Run, body["id"])
    assert run.mode == "A"
    assert {task.mode for task in session.scalars(select(Task).where(Task.run_id == run.id))} == {"A"}


def test_upload_of_a_card_with_agent_becomes_b_and_c_is_refused(session, notes, client):
    # 올리기는 한자 카드만 받는다. 에이전트(agent)는 카드의 워크플로인 B로 적히고, 단어 전용인 C는 받지 않는다
    response = upload(client, "0001.md", CARD, "C")
    assert response.status_code == 400 and response.json()["code"] == "mode_not_allowed"
    assert list(notes.iterdir()) == [] and session.scalars(select(Run)).first() is None
    response = upload(client, "0001.md", CARD, "agent")
    assert response.status_code == 200
    run = session.get(Run, response.json()["id"])
    kinds = set(session.scalars(select(Task.kind).where(Task.run_id == run.id)))
    assert run.mode == "B" and "card_agent" in kinds


def test_upload_mode_defaults_to_v2_and_bad_mode_is_400(session, notes, client):
    assert upload(client, "0001.md", CARD, "D").json()["code"] == "bad_mode"
    assert list(notes.iterdir()) == []
    response = upload(client, "0001.md", CARD)
    assert response.status_code == 200
    assert session.get(Run, response.json()["id"]).mode == "v2"


def test_upload_name_is_one_the_import_reads(session, notes, client):
    # .txt는 .md로, 숫자로 시작하지 않는 이름은 앞에 0000-을 붙인다. 넣기는 숫자로 시작하는 .md만 카드로 읽는다.
    # 이름은 NFC로 두고 폴더 밖을 가리키는 부분은 버린다.
    response = upload(client, "../" + unicodedata.normalize("NFD", "카드") + ".txt", CARD, "B")
    assert response.status_code == 200
    assert [path.name for path in notes.iterdir()] == ["0000-카드.md"]
    assert session.scalar(select(Kanji).where(Kanji.char == "明")) is not None


def test_upload_rejects_other_files(session, notes, client):
    assert upload(client, "0001.pdf", CARD).json()["code"] == "bad_file"
    response = client.post("/api/imports/upload", files={"file": ("0001.md", b"\xff\xfe\x00bad")})
    assert response.status_code == 400 and response.json()["code"] == "bad_file"
    assert client.post("/api/imports/upload", data={"mode": "A"}).status_code == 400
    assert list(notes.iterdir()) == []


# 넣기의 결과를 직접 만든다

def word(session, surface, reading):
    item = Word(surface=surface, reading=reading, source="책")
    session.add(item)
    session.flush()
    return item


def results(session, run, *, fixes=0, relations=0, examples=0, at=None):
    """넣기 하나가 낸 것처럼 고칠 후보, 에이전트의 관련어, 에이전트의 예문을 만든다."""
    at = at or run.started_at + timedelta(seconds=1)
    words = [word(session, f"語{run.id}_{index}", "ご") for index in range(max(fixes, examples, relations + 1, 1))]
    made = {"fix": [], "relation": [], "example": []}
    for index in range(fixes):
        fix = Fix(word_id=words[index].id, field="읽기", current="ご", suggestion="こ", reason="사전과 다르다",
                  note="", found_by="에이전트", created_at=at)
        session.add(fix)
        made["fix"].append(fix)
    for index in range(relations):
        relation = WordRelation(word_a_id=words[0].id, word_b_id=words[index + 1].id, kind="유의", note="비슷하다",
                                created_by="에이전트", created_at=at)
        session.add(relation)
        made["relation"].append(relation)
    for index in range(examples):
        example = Example(word_id=words[index].id, sentence=f"語を使う{index}。", reading="ごをつかう。",
                          korean="말을 쓴다.", form="語", written_by="에이전트", created_at=at)
        session.add(example)
        made["example"].append(example)
    session.flush()
    return {key: [row.id for row in rows] for key, rows in made.items()}


def make_run(session, mode="A", **fields):
    # 단어에서 생긴 임시 한자(provisional_kanji)는 카드가 아니다
    run = Run(mode=mode, report={"counts": {"kanji": {"created": 4, "updated": 1, "skipped": 7}},
                                 "provisional_kanji": ["白"], "tasks": {}}, **fields)
    session.add(run)
    session.flush()
    return run


def test_runs_summary_counts(session, client):
    started = utc_now() - timedelta(minutes=10)
    run = make_run(session, "A", started_at=started, finished_at=started + timedelta(seconds=125), tokens=4321)
    task = Task(kind="check_words", input={}, origin="넣기", run=run, status="끝남")
    other = Task(kind="relate", input={}, origin="넣기", status="끝남")
    session.add_all([task, other])
    session.flush()
    session.add_all([
        ToolCall(task_id=task.id, tool="lookup_word", arguments={}, ok=True),
        ToolCall(task_id=task.id, tool="lookup_word", arguments={}, ok=True),
        ToolCall(task_id=task.id, tool="check_example", arguments={}, ok=False, message="task_not_active"),
        ToolCall(task_id=other.id, tool="lookup_word", arguments={}, ok=True),
    ])
    # 서버가 거절한 예문: 한국어가 빈 답 하나, 맞는 답 하나
    row = {"ref": 1, "surface": "勘案", "reading": "かんあん", "glosses": ["감안"], "pos": "명사, する동사",
           "count": 2, "existing": []}
    good = {"ref": 1, "sentence": "事情を勘案する。", "reading": "じじょうをかんあんする。", "korean": "사정을 감안한다.",
            "form": "勘案", "unsure": False}
    session.add(Task(kind="example", input={"words": [row]}, target={"word": [1]}, origin="넣기", run=run,
                     status="끝남", output={"examples": [good, {**good, "sentence": "勘案。", "korean": ""}]}))
    results(session, run, fixes=2, relations=3, examples=4)
    session.add(Judgment(run_id=run.id, target="fix", target_id=1, verdict="맞음"))
    session.add(Judgment(run_id=run.id, target="relation", target_id=1, verdict="맞음"))
    session.add(Judgment(run_id=run.id, target="relation", target_id=2, verdict="틀림"))
    session.commit()

    runs = client.get("/api/experiment/runs").json()["runs"]
    assert len(runs) == 1
    summary = runs[0]
    assert {key: summary[key] for key in (
        "run_id", "mode", "cards", "tokens", "seconds", "tool_calls", "tool_refused",
        "fixes", "examples", "examples_rejected", "relations",
    )} == {
        "run_id": run.id, "mode": "A", "cards": 4, "tokens": 4321, "seconds": 125, "tool_calls": 3,
        "tool_refused": 1, "fixes": 2, "examples": 4, "examples_rejected": 1, "relations": 3,
    }
    assert summary["judged"] == {"fix": [1, 1, 0], "relation": [1, 2, 0], "example": [0, 0, 0]}
    assert summary["started_at"] and summary["finished_at"]


def test_runs_summary_b_counts_refused_add_example(session, client):
    run = make_run(session, "B")
    task = Task(kind="card_agent", input={}, origin="넣기", run=run, status="진행 중")
    session.add(task)
    session.flush()
    session.add_all([
        ToolCall(task_id=task.id, tool="add_example", arguments={}, ok=False, message="단어가 없다"),
        ToolCall(task_id=task.id, tool="add_example", arguments={}, ok=False, message="넷째 예문"),
        ToolCall(task_id=task.id, tool="add_example", arguments={}, ok=True),
        ToolCall(task_id=task.id, tool="propose_fix", arguments={}, ok=False, message="중복"),
    ])
    session.commit()
    summary, = client.get("/api/experiment/runs").json()["runs"]
    assert (summary["tool_calls"], summary["tool_refused"], summary["examples_rejected"]) == (4, 3, 2)
    # 안 끝난 넣기는 지금까지 걸린 시간이다
    assert summary["finished_at"] is None and summary["seconds"] >= 0


def test_rows_after_next_run_belong_to_next_run(session, client):
    first = make_run(session, "v2", started_at=utc_now() - timedelta(hours=2))
    second = make_run(session, "A", started_at=utc_now() - timedelta(hours=1))
    results(session, first, fixes=1, relations=2, examples=3)
    results(session, second, fixes=4, relations=1, examples=1)
    # 내가 쓴 관련어와 예문, 문법의 후보는 세지 않는다
    a, b = word(session, "甲", "こう"), word(session, "乙", "おつ")
    session.add(WordRelation(word_a_id=a.id, word_b_id=b.id, kind="반의", created_by="나"))
    session.add(Example(word_id=a.id, sentence="甲だ。", reading="こうだ。", korean="갑이다.", form="甲", written_by="나"))
    session.commit()
    runs = {run["run_id"]: run for run in client.get("/api/experiment/runs").json()["runs"]}
    assert [run["run_id"] for run in client.get("/api/experiment/runs").json()["runs"]] == [second.id, first.id]
    assert (runs[first.id]["fixes"], runs[first.id]["relations"], runs[first.id]["examples"]) == (1, 2, 3)
    assert (runs[second.id]["fixes"], runs[second.id]["relations"], runs[second.id]["examples"]) == (4, 1, 1)


# 표본

def test_sample_sizes(session, client):
    run = make_run(session)
    made = results(session, run, fixes=13, relations=15, examples=4)
    session.commit()
    sample = client.get(f"/api/experiment/runs/{run.id}/sample").json()
    assert sample["run_id"] == run.id and sample["mode"] == "A"
    assert [row["target_id"] for row in sample["fix"]] == made["fix"]
    assert len(sample["relation"]) == 10 and set(row["target_id"] for row in sample["relation"]) <= set(made["relation"])
    assert [row["target_id"] for row in sample["example"]] == made["example"]
    fix = sample["fix"][0]
    assert (fix["field"], fix["current"], fix["suggestion"], fix["reason"], fix["verdict"]) == (
        "읽기", "ご", "こ", "사전과 다르다", None)
    assert fix["label"].startswith("語")
    relation = sample["relation"][0]
    assert relation["kind"] == "유의" and "↔" in relation["label"] and relation["note"] == "비슷하다"
    example = sample["example"][0]
    assert example["sentence"].startswith("語を使う") and example["korean"] == "말을 쓴다."


def test_sample_is_stable_for_same_run(session, client):
    run = make_run(session)
    results(session, run, relations=30, examples=25)
    session.commit()
    first = client.get(f"/api/experiment/runs/{run.id}/sample").json()
    again = client.get(f"/api/experiment/runs/{run.id}/sample").json()
    assert first == again
    ids = [row["target_id"] for row in first["relation"]]
    assert ids == sorted(ids) and len(ids) == 10


def test_sample_of_missing_run_is_404(session, client):
    response = client.get("/api/experiment/runs/99/sample")
    assert response.status_code == 404 and response.json()["code"] == "not_found"


# 판정

def test_judgment_overwrites(session, client):
    run = make_run(session)
    made = results(session, run, examples=2)
    session.commit()
    target = made["example"][1]
    body = {"run_id": run.id, "target": "example", "target_id": target, "verdict": "맞음"}
    assert client.post("/api/experiment/judgments", json=body).json() == body
    assert client.post("/api/experiment/judgments", json={**body, "verdict": "틀림"}).status_code == 200
    rows = session.scalars(select(Judgment)).all()
    assert [(row.target, row.target_id, row.verdict) for row in rows] == [("example", target, "틀림")]
    sample = client.get(f"/api/experiment/runs/{run.id}/sample").json()
    assert [row["verdict"] for row in sample["example"]] == [None, "틀림"]
    summary, = client.get("/api/experiment/runs").json()["runs"]
    assert summary["judged"]["example"] == [0, 1, 0]


def test_judgment_rejects_bad_body(session, client):
    run = make_run(session)
    made = results(session, run, fixes=1)
    session.commit()
    body = {"run_id": run.id, "target": "fix", "target_id": made["fix"][0], "verdict": "맞음"}
    for bad in ({**body, "target": "word"}, {**body, "verdict": "글쎄"}, {**body, "target_id": "1"}, [body]):
        response = client.post("/api/experiment/judgments", json=bad)
        assert response.status_code == 400 and response.json()["code"] == "bad_request"
    assert client.post("/api/experiment/judgments", json={**body, "run_id": 99}).status_code == 404
    assert client.post("/api/experiment/judgments", json={**body, "target_id": 999}).status_code == 404
    assert session.scalars(select(Judgment)).first() is None


def test_unsure_is_kept_and_counted_apart_from_the_rate(session, client):
    run = make_run(session)
    made = results(session, run, fixes=3)
    session.commit()
    for target_id, verdict in zip(made["fix"], ("맞음", "애매", "틀림")):
        body = {"run_id": run.id, "target": "fix", "target_id": target_id, "verdict": verdict}
        assert client.post("/api/experiment/judgments", json=body).status_code == 200
    summary = client.get("/api/experiment/runs").json()["runs"][0]
    assert summary["judged"]["fix"] == [1, 2, 1]
    sample = client.get(f"/api/experiment/runs/{run.id}/sample").json()
    assert sorted(row["verdict"] for row in sample["fix"]) == ["맞음", "애매", "틀림"]


# 리뷰에서 나온 것(07b)

def test_run_is_finished_only_when_background_tasks_are_done(session, client):
    # close_finished_runs는 예문(뒤에서 도는 종류)을 기다리지 않고 끝을 채운다. 실험은 예문까지 기다린다.
    started = utc_now() - timedelta(minutes=30)
    run = make_run(session, "v2", started_at=started, finished_at=started + timedelta(seconds=60))
    check = Task(kind="check_words", input={}, origin="넣기", run=run, status="끝남",
                 finished_at=started + timedelta(seconds=60))
    example = Task(kind="example", input={"words": []}, origin="넣기", run=run, status="대기")
    session.add_all([check, example])
    session.commit()
    summary, = client.get("/api/experiment/runs").json()["runs"]
    assert summary["finished_at"] is None and summary["active_tasks"] == 1
    assert summary["seconds"] >= 29 * 60
    assert client.get(f"/api/experiment/runs/{run.id}/sample").json()["finished"] is False

    # 끝난 때는 그 넣기의 작업이 끝난 가장 늦은 때다
    example.status, example.finished_at = "끝남", started + timedelta(seconds=300)
    session.commit()
    summary, = client.get("/api/experiment/runs").json()["runs"]
    assert summary["active_tasks"] == 0 and summary["seconds"] == 300
    assert summary["finished_at"] == (started + timedelta(seconds=300)).astimezone().isoformat(timespec="seconds")
    assert client.get(f"/api/experiment/runs/{run.id}/sample").json()["finished"] is True


def test_run_error_is_shown(session, client):
    run = Run(mode="A", report={"error": "사전이 없다"})
    session.add(run)
    session.commit()
    summary, = client.get("/api/experiment/runs").json()["runs"]
    assert summary["error"] == "사전이 없다" and summary["finished_at"] is not None and summary["cards"] == 0


def test_import_is_409_while_a_run_has_active_tasks(session, notes, client):
    # 같은 단어장에 두 번째 넣기를 하면 앞 넣기의 결과(시각 구간으로 가른다)를 빼앗는다
    run = make_run(session, "A")
    session.add(Task(kind="example", input={}, origin="넣기", run=run, status="진행 중"))
    session.commit()
    response = upload(client, "0001.md", CARD, "B")
    assert response.status_code == 409 and response.json()["code"] == "conflict"
    assert f"#{run.id}" in response.json()["message"]
    assert list(notes.iterdir()) == []
    write(notes, "0001.md", CARD)
    assert client.post("/api/imports", json={"mode": "A"}).status_code == 409
    assert session.scalar(select(func.count()).select_from(Run)) == 1


def test_judged_counts_only_targets_in_the_runs_window(session, client):
    first = make_run(session, "v2", started_at=utc_now() - timedelta(hours=2))
    second = make_run(session, "A", started_at=utc_now() - timedelta(hours=1))
    mine = results(session, first, relations=2)
    later = results(session, second, relations=1)
    session.add_all([
        Judgment(run_id=first.id, target="relation", target_id=mine["relation"][0], verdict="맞음"),
        # 앞 넣기에서 판정했지만 지금은 뒤 넣기의 구간에 드는 관련어
        Judgment(run_id=first.id, target="relation", target_id=later["relation"][0], verdict="틀림"),
    ])
    session.commit()
    runs = {run["run_id"]: run for run in client.get("/api/experiment/runs").json()["runs"]}
    assert runs[first.id]["judged"]["relation"] == [1, 1, 0]


def test_upload_runs_the_import_off_the_event_loop(session, notes, client, monkeypatch):
    # run_import는 오래 걸린다. 이벤트 루프에서 부르면 그동안 도구 호출(/api/tools/*)도 멈춘다.
    import asyncio

    import yomori.api.experiment as api
    seen = {}
    real = api.run_import

    def spy(*args, **kwargs):
        try:
            asyncio.get_running_loop()
            seen["loop"] = True
        except RuntimeError:
            seen["loop"] = False
        return real(*args, **kwargs)

    monkeypatch.setattr(api, "run_import", spy)
    assert upload(client, "0001.md", CARD, "A").status_code == 200
    assert seen == {"loop": False}

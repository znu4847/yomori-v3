from datetime import datetime

from fastapi.testclient import TestClient
from sqlalchemy import select

from helpers import BACKEND_OPTIONS
from test_import_run import notes, write
from yomori.api.imports import import_lock
from yomori.config import get_settings
from yomori.importer.run import run_import
from yomori.main import create_app
from yomori.models import Run, Task


def test_import_endpoints(session, notes):
    write(notes, "어휘/시간.md", "勘案 かんあん 감안\n")
    with TestClient(create_app(), backend_options=BACKEND_OPTIONS) as client:
        assert client.get("/api/imports/latest").json() == {
            "code": "not_found", "message": "그런 실행 기록이 없습니다",
        }
        assert client.get("/api/imports/100").status_code == 404
        with import_lock:
            response = client.post("/api/imports")
        assert response.status_code == 409 and response.json()["code"] == "conflict"
        assert session.scalars(select(Run)).first() is None

        response = client.post("/api/imports")
        assert response.status_code == 200
        started = response.json()
        assert set(started) == {"id", "started_at", "created", "updated", "skipped", "queued_tasks"}
        assert datetime.fromisoformat(started["started_at"]).utcoffset() is not None
        # 단어 하나와 임시 한자 둘(勘, 案). 작업은 검사, 한자 뜻, 예문이다
        assert (started["created"], started["updated"], started["skipped"], started["queued_tasks"]) == (3, 0, 0, 3)
        detail = client.get(f"/api/imports/{started['id']}").json()
        assert detail == client.get("/api/imports/latest").json()
        assert set(detail) == set(started) | {"finished_at", "tokens", "report"}
        assert detail["finished_at"] is None and detail["tokens"] == 0
        assert detail["report"]["tasks"]["check_words"] == 1
        check, meaning, example = session.scalars(select(Task).order_by(Task.id))
        assert (check.kind, meaning.kind, example.kind) == ("check_words", "kanji_meaning", "example")
        check.status = "진행 중"
        session.commit()
        # 남은 작업에는 예문도 센다.
        assert client.get("/api/imports/latest").json()["queued_tasks"] == 3
        check.status = meaning.status = "끝남"
        session.commit()
        assert client.get("/api/imports/latest").json()["queued_tasks"] == 1
        # v3: 앞 넣기의 작업(예문까지)이 남아 있으면 새 넣기를 받지 않는다
        busy = client.post("/api/imports")
        assert busy.status_code == 409 and busy.json()["code"] == "conflict"
        assert f"#{started['id']}" in busy.json()["message"]
        example.status = "끝남"
        session.commit()
        repeat = client.post("/api/imports").json()
        # 끝난 예문 작업이 예문을 주지 않았으니 그 단어의 예문을 다시 묻는다(뒤에서 도는 종류뿐이다)
        assert repeat["queued_tasks"] == 1
        latest = client.get("/api/imports/latest").json()
        assert latest["id"] == repeat["id"]
        assert datetime.fromisoformat(latest["finished_at"]).utcoffset() is not None


def test_missing_folder(session, tmp_path, monkeypatch):
    monkeypatch.setenv("YOMORI_NOTES_DIR", str(tmp_path / "없음"))
    with TestClient(create_app(), backend_options=BACKEND_OPTIONS) as client:
        response = client.post("/api/imports")
        assert response.status_code == 409 and response.json()["code"] == "conflict"
        assert client.get("/api/imports/latest").status_code == 404


def test_import_error_has_a_report(session, notes):
    (notes / "0001.md").write_bytes(b"\xff")
    with TestClient(create_app(), backend_options=BACKEND_OPTIONS) as client:
        response = client.post("/api/imports")
        assert response.status_code == 500 and response.json()["code"] == "server_error"
        run = client.get("/api/imports/latest").json()
        assert run["finished_at"] is None and run["queued_tasks"] == 0
        assert list(run["report"]) == ["error"]


def test_reimport_through_api_prunes_pending_batches(session, notes):
    # 앱의 세션은 저절로 내보내지 않는다. 그런 세션으로 넣어도 대기 중인 묶음이 정리되는지 본다.
    # v3에서는 작업이 남은 동안 주소로 다시 넣지 못하므로(409) 두 번째부터는 같은 모양의 세션으로 run_import를 부른다.
    write(notes, "어휘/시간.md", "明日 あした 내일\n峠々 とうとう 고개\n")
    with TestClient(create_app(), backend_options=BACKEND_OPTIONS) as client:
        first = client.post("/api/imports").json()
        assert client.post("/api/imports").status_code == 409
        session.autoflush = False
        reading, = session.scalars(select(Task).where(Task.kind == "reading_type"))
        meaning, = session.scalars(select(Task).where(Task.kind == "kanji_meaning"))
        assert len(reading.target["word"]) == 2 and meaning.target == {"kanji": ["明", "日", "峠"]}
        tomorrow_id, pass_id = reading.target["word"]

        write(notes, "0001.md", "## 明 밝을 명\n0001\n### 특\n明日 あした 내일\n")
        write(notes, "0002.md", "## 日 날 일\n0002\n### 특\n明日 あした 내일\n")
        run_import(session, get_settings())
        session.expire_all()
        # 카드가 읽기 종류를 모두 정한 단어와 등록이 된 한자만 묶음에서 빠진다.
        assert reading.target == {"word": [pass_id]}
        assert [row["surface"] for row in reading.input["words"]] == ["峠々"] and reading.input["words"][0]["ref"] == 1
        assert meaning.target == {"kanji": ["峠"]} and [row["char"] for row in meaning.input["kanji"]] == ["峠"]

        for check in session.scalars(select(Task).where(Task.kind == "check_words")):
            session.delete(check)
        session.commit()
        write(notes, "0003.md", "## 峠 고개 상\n0003\n### 훈독\n峠々 とうとう 고개\n")
        run_import(session, get_settings())
        assert session.autoflush is False
        session.expire_all()
        assert session.scalars(select(Task).where(Task.kind.in_(["reading_type", "kanji_meaning"]))).all() == []
        assert client.get(f"/api/imports/{first['id']}").json()["finished_at"] is not None


def test_errors_of_the_framework_have_the_same_shape(session, notes):
    with TestClient(create_app(), backend_options=BACKEND_OPTIONS) as client:
        # 없는 주소와 그 주소에서 쓸 수 없는 메서드
        for path in ("/api/nothing", "/api/kanji/明/nothing", "/api"):
            response = client.get(path)
            assert (response.status_code, response.json()) == (404, {"code": "not_found", "message": "그런 주소가 없다"}), path
        response = client.delete("/api/imports")
        assert (response.status_code, response.json()) == (
            405, {"code": "method_not_allowed", "message": "이 주소에서 쓸 수 없는 메서드다"},
        )
        # v3 노트 넣기의 목록(GET)이 생겼다. 틀(Starlette)은 먼저 맞은 주소의 메서드만 알린다
        assert response.headers["allow"] == "GET"
        # 깨진 JSON은 형식이 맞지 않는 것이다.
        for path in ("/api/agent/tasks/claim",):
            response = client.post(path, content="{surface", headers={"content-type": "application/json"})
            assert (response.status_code, response.json()) == (400, {"code": "invalid", "message": "JSON으로 읽을 수 없다"}), path
        # 주소가 스스로 답하는 오류는 그대로다.
        assert client.get("/api/words/1").json() == {"code": "not_found", "message": "그런 단어가 없습니다"}
        # /api 밖의 주소는 틀이 주는 그대로다.
        assert client.get("/nothing").json() == {"detail": "Not Found"}
        assert client.get("/apix").json() == {"detail": "Not Found"}

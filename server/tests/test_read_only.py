"""공개 데모의 읽기 전용(`YOMORI_READ_ONLY=1`). 명세 "v3 개요"의 "공개 데모"."""
import re

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from sqlalchemy import event, func, select

from helpers import BACKEND_OPTIONS
from yomori.main import create_app
from yomori.models import Fix, Judgment, Kanji, Run, Word, WordKanji

READ_ONLY = {"code": "read_only", "message": "공개 데모는 읽기만 할 수 있습니다"}


def fill(session) -> dict[str, int]:
    kanji = Kanji(char="賄", status="등록", book_id="1")
    word = Word(surface="賄賂", reading="わいろ", source="책", needs_review=True)
    session.add_all([kanji, word])
    session.flush()
    session.add(WordKanji(word=word, kanji=kanji, position=1))
    run = Run(mode="v2")
    session.add(run)
    session.flush()
    fix = Fix(word_id=word.id, field="읽기", current="わいろ", suggestion="わいろう", reason="시험", note="시험",
              found_by="코드")
    session.add(fix)
    session.commit()
    return {"word": word.id, "run": run.id, "fix": fix.id}


def concrete(path: str, ids: dict[str, int]) -> str:
    """주소의 자리표시를 실제 값으로 채운다."""
    names = {"char": "賄", "id": str(ids["word"]), "run_id": str(ids["run"]), "peer_id": "p1",
             "draft_id": "x", "name": "lookup_word"}
    return re.sub(r"\{(\w+)(?::\w+)?\}", lambda found: names.get(found.group(1), "1"), path)


def flat(routes) -> list[APIRoute]:
    found = []
    for route in routes:
        if isinstance(route, APIRoute):
            found.append(route)
        elif (inner := getattr(route, "original_router", None)) is not None:
            found.extend(flat(inner.routes))
    return found


def api_routes(app) -> list[tuple[str, str]]:
    return [
        (method, route.path)
        for route in flat(app.routes) if route.path.startswith("/api")
        for method in sorted(route.methods)
    ]


@pytest.fixture
def read_only(database, monkeypatch):
    monkeypatch.setenv("YOMORI_READ_ONLY", "1")
    with TestClient(create_app(), backend_options=BACKEND_OPTIONS) as client:
        yield client


def writes_of(client) -> list[str]:
    statements: list[str] = []
    with client.app.state.sessions() as app_session:
        engine = app_session.get_bind()

    def record(_conn, _cursor, statement, _parameters, _context, _executemany):
        if re.match(r"\s*(INSERT|UPDATE|DELETE|REPLACE|CREATE|DROP|ALTER)", statement, re.IGNORECASE):
            statements.append(statement)

    event.listen(engine, "before_cursor_execute", record)
    return statements


def test_every_api_write_is_refused(session, read_only):
    ids = fill(session)
    written = writes_of(read_only)
    routes = [(method, path) for method, path in api_routes(read_only.app) if method not in {"GET", "HEAD"}]
    # 작업꾼, MCP 도구, 넣기, 고침, 판정, 확인이 모두 들어 있는지
    paths = {path for _, path in routes}
    for expected in ("/api/agent/tasks/claim", "/api/tools/{name}", "/api/imports/upload", "/api/imports/note",
                     "/api/fixes/{id}/apply", "/api/experiment/judgments", "/api/kanji/{char}/confirm",
                     "/api/agent/tasks/{id}/events", "/api/imports/{id}/cancel", "/api/lab/{peer_id}/judgments"):
        assert expected in paths
    for method, path in routes:
        response = read_only.request(method, concrete(path, ids), json={"run_id": ids["run"]})
        assert (method, path, response.status_code, response.json()) == (method, path, 403, READ_ONLY)
    # 주소가 없거나 다른 메서드로 와도 쓰지 않는다
    for method, path in (("PUT", "/api/kanji"), ("DELETE", "/api/words/1"), ("PATCH", "/api/nowhere"),
                         ("POST", "/api"), ("OPTIONS", "/api/kanji")):
        response = read_only.request(method, path)
        assert (method, path, response.status_code, response.json()) == (method, path, 403, READ_ONLY)
    assert written == []
    session.expire_all()
    assert session.scalar(select(Fix.status).where(Fix.id == ids["fix"])) == "대기"
    assert session.scalar(select(func.count()).select_from(Judgment)) == 0
    assert session.scalar(select(Word.needs_review).where(Word.id == ids["word"])) is True


def test_reads_still_work_and_say_read_only(session, read_only):
    ids = fill(session)
    written = writes_of(read_only)
    assert read_only.get("/api/status").json()["read_only"] is True
    assert [item["char"] for item in read_only.get("/api/kanji").json()["items"]] == ["賄"]
    for path in ("/api/kanji/賄", f"/api/words/{ids['word']}", "/api/fixes", "/api/fixes/pending",
                 "/api/imports", f"/api/imports/{ids['run']}/workflow", f"/api/imports/{ids['run']}/tasks",
                 "/api/experiment/runs", f"/api/experiment/runs/{ids['run']}/sample", "/api/lab/runs"):
        assert (path, read_only.get(path).status_code) == (path, 200)
    # HEAD는 막지 않는다(GET 주소에 HEAD를 따로 두지 않아 405다)
    assert read_only.head("/api/kanji").status_code == 405
    # 읽기 주소를 모두 불러도 쓰지 않는다
    for method, path in api_routes(read_only.app):
        if method == "GET":
            read_only.get(concrete(path, ids))
    assert written == []


def test_read_only_does_not_run_the_import_queue(session, read_only):
    assert read_only.app.state.import_queue is None


def test_off_by_default(session, database, monkeypatch):
    monkeypatch.delenv("YOMORI_READ_ONLY", raising=False)
    ids = fill(session)
    with TestClient(create_app(run_queue=False), backend_options=BACKEND_OPTIONS) as client:
        assert client.get("/api/status").json()["read_only"] is False
        assert client.post(f"/api/words/{ids['word']}/confirm").status_code == 204
    session.expire_all()
    assert session.scalar(select(Word.needs_review).where(Word.id == ids["word"])) is False


def test_given_settings_decide_both(session, database, monkeypatch):
    # 막는 것과 알리는 것이 같은 값을 본다
    monkeypatch.delenv("YOMORI_READ_ONLY", raising=False)
    from dataclasses import replace
    from yomori.config import get_settings
    with TestClient(create_app(replace(get_settings(), read_only=True)), backend_options=BACKEND_OPTIONS) as client:
        assert client.get("/api/status").json()["read_only"] is True
        assert client.post("/api/kanji/x/confirm").json() == READ_ONLY


@pytest.mark.parametrize("value", ["0", "", "true", "yes"])
def test_only_one_turns_it_on(session, database, monkeypatch, value):
    monkeypatch.setenv("YOMORI_READ_ONLY", value)
    with TestClient(create_app(run_queue=False), backend_options=BACKEND_OPTIONS) as client:
        assert client.get("/api/status").json()["read_only"] is False

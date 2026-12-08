from contextlib import closing
from importlib.util import find_spec

from fastapi import Request
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from conftest import TABLES

# 소켓 쓰기가 차단된 환경에서도 테스트 루프를 깨울 수 있다.
BACKEND_OPTIONS = {"use_uvloop": find_spec("uvloop") is not None}


def test_admin_lists_and_forms(database):
    from yomori.main import create_app

    with TestClient(create_app(), backend_options=BACKEND_OPTIONS) as client:
        assert client.get("/admin").status_code == 200
        for table in TABLES:
            identity = table.replace("_", "-")
            assert client.get(f"/admin/{identity}/list").status_code == 200
            form = client.get(f"/admin/{identity}/create")
            assert form.status_code == 200
            assert 'name="edited"' not in form.text


def test_word_creation_editing_and_search(database):
    from yomori.main import create_app
    from yomori.models import Word, WordGloss

    with TestClient(create_app(), backend_options=BACKEND_OPTIONS) as client, Session(database[1]) as session:
        form = client.get("/admin/word/create").text
        assert "<select" in form and 'value="책"' in form
        assert 'name="created_at"' not in form and 'name="updated_at"' not in form
        assert 'name="gloss_key"' not in client.get("/admin/word-gloss/create").text

        fields = {"surface": "工場", "reading": "こうじょう", "source": "책", "review_note": "검토 사유"}
        response = client.post("/admin/word/create", data={**fields, "edited": "y"}, follow_redirects=False)
        assert response.status_code == 302, response.text
        word = session.scalars(select(Word)).one()
        assert not word.edited
        edit_url = f"/admin/word/edit/{word.id}"
        edit_form = client.get(edit_url)
        assert edit_form.status_code == 200
        assert 'name="edited"' not in edit_form.text
        response = client.post(edit_url, data={**fields, "pos": "명사"}, follow_redirects=False)
        assert response.status_code == 302, response.text
        session.refresh(word)
        assert word.pos == "명사" and word.edited
        session.add(WordGloss(word=word, position=1, gloss="생산 시설", written_by="옮겨 적음"))
        session.commit()

        for term in ("工場", "こうじょう", "생산 시설", "검토 사유"):
            response = client.get("/admin/word/list", params={"search": term})
            assert response.status_code == 200 and "こうじょう" in response.text
        assert "こうじょう" not in client.get("/admin/word/list", params={"search": "찾을 수 없는 뜻"}).text


def test_app_session_factory_and_dependency(database):
    from yomori.db import get_session
    from yomori.main import create_app
    from yomori.models import Word

    app = create_app()
    with TestClient(app, backend_options=BACKEND_OPTIONS):
        with app.state.sessions() as session:
            assert session.scalars(select(Word)).all() == []
            bind = session.get_bind()
        request = Request({"type": "http", "app": app})
        with closing(get_session(request)) as dependency:
            session = next(dependency)
            assert session.get_bind() is bind
            session.add(Word(surface="明日", reading="あす", source="책"))
            session.flush()
        assert not session.in_transaction()
        with app.state.sessions() as session:
            assert session.scalars(select(Word)).all() == []


def test_word_list_filters_needs_review(database, session):
    from yomori.main import create_app
    from yomori.models import Word

    session.add_all([
        Word(surface="工場", reading="こうじょう", source="책", needs_review=True),
        Word(surface="学校", reading="がっこう", source="책"),
    ])
    session.commit()

    with TestClient(create_app(), backend_options=BACKEND_OPTIONS) as client:
        url = "/admin/word/list"
        unfiltered = client.get(url)
        assert unfiltered.status_code == 200
        assert "こうじょう" in unfiltered.text and "がっこう" in unfiltered.text
        filtered = client.get(url, params={"needs_review": "true"})
        assert filtered.status_code == 200
        assert "こうじょう" in filtered.text and "がっこう" not in filtered.text


def test_admin_apps_keep_separate_databases(database, tmp_path, monkeypatch):
    from alembic import command

    from yomori.main import create_app

    with TestClient(create_app(), backend_options=BACKEND_OPTIONS) as first:
        monkeypatch.setenv("YOMORI_DATA_DIR", str(tmp_path / "second"))
        command.upgrade(database[0], "head")
        with TestClient(create_app(), backend_options=BACKEND_OPTIONS) as second:
            fields = {"surface": "勘案", "reading": "かんあん", "source": "책"}
            response = first.post("/admin/word/create", data=fields, follow_redirects=False)
            assert response.status_code == 302
            assert "かんあん" in first.get("/admin/word/list").text
            assert "かんあん" not in second.get("/admin/word/list").text


def test_grammar_example_made_in_admin_is_mine(database):
    # 관리 화면에서 만든 문형의 예문은 "나"가 쓴 것이다. 에이전트가 지우거나 덮지 않는다.
    from yomori.main import create_app
    from yomori.models import GrammarExample, GrammarItem, GrammarNote

    with TestClient(create_app(), backend_options=BACKEND_OPTIONS) as client, Session(database[1]) as session:
        note = GrammarNote(file="문법.md", title="문법", source_hash="-")
        session.add(GrammarItem(note=note, theme="가", position=1, line=1, pattern="〜かたわら", meaning="~하는 한편"))
        session.commit()
        item_id = session.scalars(select(GrammarItem)).one().id
        form = client.get("/admin/grammar-example/create").text
        assert 'name="source_hash"' not in form
        fields = {
            "item": str(item_id), "sentence": "仕事のかたわら。", "pieces": '[["仕事", "しごと"], ["のかたわら。", ""]]',
            "korean": "일하는 한편.", "written_by": "에이전트",
        }
        response = client.post("/admin/grammar-example/create", data=fields, follow_redirects=False)
        assert response.status_code == 302, response.text
        example = session.scalars(select(GrammarExample)).one()
        assert example.written_by == "나" and example.pieces == [["仕事", "しごと"], ["のかたわら。", ""]]

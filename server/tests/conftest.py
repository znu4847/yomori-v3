from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy.orm import Session

SERVER = Path(__file__).resolve().parents[1]
TABLES = {
    "kanji", "kanji_reading", "word", "word_gloss", "category", "memo",
    "word_kanji", "word_category", "memo_link", "word_relation", "word_outside",
    "run", "task", "intake", "suggested_category", "token_use", "fix", "example",
    "quiz_miss", "quiz_tally", "review_state", "review_setting", "review_new_word", "recommendation", "recommendation_item",
    "grammar_note", "grammar_item", "grammar_example", "tool_call", "judgment", "task_attempt", "agent_event",
}


@pytest.fixture
def database(tmp_path, monkeypatch):
    from yomori.db import make_engine

    monkeypatch.setenv("YOMORI_DATA_DIR", str(tmp_path / "data"))
    config = Config(str(SERVER / "alembic.ini"))
    command.upgrade(config, "head")
    engine = make_engine()
    try:
        yield config, engine
    finally:
        engine.dispose()


@pytest.fixture
def session(database):
    with Session(database[1]) as session:
        yield session


@pytest.fixture(autouse=True)
def hermes_home(tmp_path, monkeypatch):
    # 시험은 이 기계의 Hermes 기록(~/.hermes)을 읽지 않는다. 가짜 hermes는 여기에 state.db를 쓴다.
    home = tmp_path / "hermes-home"
    monkeypatch.setenv("HERMES_HOME", str(home))
    return home

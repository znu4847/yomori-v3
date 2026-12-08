from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy.orm import Session

SERVER = Path(__file__).resolve().parents[1]
TABLES = {
    "kanji", "kanji_reading", "word", "word_gloss", "category", "memo",
    "word_kanji", "word_category", "memo_link", "word_relation",
    "run", "task", "intake", "suggested_category", "token_use", "fix", "example",
    "quiz_miss", "quiz_tally", "review_state", "review_setting", "review_new_word", "recommendation", "recommendation_item",
    "grammar_note", "grammar_item", "grammar_example", "tool_call", "judgment",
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

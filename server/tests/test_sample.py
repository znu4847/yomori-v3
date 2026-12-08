import subprocess
import sys

from fastapi.testclient import TestClient
from sqlalchemy import func, select

from conftest import SERVER
from test_admin import BACKEND_OPTIONS
from yomori.main import create_app
from yomori.models import Category, Kanji, Memo, Word


def run_sample():
    return subprocess.run(
        [sys.executable, "-m", "yomori.sample"], cwd=SERVER, capture_output=True, text=True,
    )


def test_sample_inserts_once(session):
    first = run_sample()
    assert first.returncode == 0, first.stderr
    models = (Kanji, Word, Category, Memo)
    counts = [session.scalar(select(func.count()).select_from(model)) for model in models]
    assert 115 <= counts[0] <= 130
    assert counts[1:] == [31, 4, 3]
    assert len(first.stdout.splitlines()) == 1
    assert all(str(count) in first.stdout for count in counts)

    second = run_sample()
    assert second.returncode != 0
    assert "이미 자료가" in second.stdout + second.stderr
    assert [session.scalar(select(func.count()).select_from(model)) for model in models] == counts

    with TestClient(create_app(), backend_options=BACKEND_OPTIONS) as client:
        response = client.get("/api/kanji/明")
        assert response.status_code == 200
        detail = response.json()
        assert detail["word_count"] == 12
        same_on = next(group for group in detail["same_on"] if group["reading"] == "めい")
        assert {card["char"] for card in same_on["kanji"]} >= set("名命迷鳴")


def test_sample_refuses_dictionary_with_only_a_word(session):
    session.add(Word(surface="もう", reading="もう", source="어휘 노트"))
    session.commit()

    result = run_sample()
    assert result.returncode != 0
    assert "이미 자료가" in result.stdout + result.stderr
    assert session.scalars(select(Word.surface)).all() == ["もう"]
    assert session.scalars(select(Kanji)).all() == []

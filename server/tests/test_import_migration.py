from alembic import command
from sqlalchemy import JSON, column, insert, inspect, select, table
from sqlalchemy.orm import Session

from yomori.config import get_settings
from yomori.models import Intake, Kanji, Task, Word, WordGloss, WordKanji


def test_default_notes_folder_is_not_created(tmp_path, monkeypatch):
    monkeypatch.setenv("YOMORI_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.delenv("YOMORI_NOTES_DIR", raising=False)
    settings = get_settings()
    assert settings.notes_dir == tmp_path / "data" / "notes" / "N1"
    assert not settings.notes_dir.parent.exists()


def test_source_hash_migration_preserves_rows_and_sequence(database):
    config, engine = database
    with Session(engine) as session:
        word = Word(surface="明日", reading="あした", source="책", source_hash="hash")
        deleted = Word(surface="明日", reading="あす", source="책")
        session.add_all([word, deleted])
        session.add_all([
            WordGloss(word=word, position=1, gloss="내일", written_by="옮겨 적음"),
            Intake(word=word, surface="明日", status="끝남"),
        ])
        session.flush()
        word_id, deleted_id = word.id, deleted.id
        session.delete(deleted)
        session.commit()

    command.downgrade(config, "0001")
    assert "source_hash" not in {column["name"] for column in inspect(engine).get_columns("word")}
    command.upgrade(config, "head")

    with Session(engine) as session:
        word = session.get(Word, word_id)
        assert word.source_hash is None
        assert session.scalars(select(WordGloss)).one().word_id == word_id
        assert session.scalars(select(Intake)).one().word_id == word_id
        new_word = Word(surface="明日", reading="あす", source="책")
        session.add(new_word)
        session.flush()
        assert new_word.id > deleted_id


def test_old_single_tasks_become_batches_of_one(database):
    # 03이 올린 하나짜리 `reading_type`, `kanji_meaning`이 쌓여 있는 데이터베이스를 올린다.
    config, engine = database
    # 단어는 지금의 표로 먼저 넣는다. 단어의 표에는 그 뒤에 칸이 더해져 지금의 모델로는 옛 표에 넣을 수 없다.
    with Session(engine) as session:
        word = Word(surface="袋叩き", reading="ふくろだたき", source="책")
        bag, knock = Kanji(char="袋", status="등록"), Kanji(char="叩", status="임시")
        session.add_all([
            word, WordKanji(word=word, kanji=bag, position=1), WordKanji(word=word, kanji=knock, position=2),
        ])
        session.commit()
        word_id = word.id
    command.downgrade(config, "0002")
    assert "token_use" not in inspect(engine).get_table_names()
    letters = [{"char": "袋", "on": ["たい"], "kun": ["ふくろ"]}, {"char": "叩", "on": [], "kun": []}]
    examples = [{"surface": "叩く", "reading": "たたく", "glosses": ["두드리다"]}]
    # 작업의 표에도 그 뒤에 칸(v3의 방식)이 더해져 지금의 모델로는 옛 표에 넣을 수 없다. 옛 칸만 적는다.
    old_task = table(
        "task", column("kind"), column("origin"), column("status"), column("attempts"), column("tokens"),
        column("created_at"), column("target", JSON), column("input", JSON),
    )
    rows = [
        ("reading_type", {"word": [word_id]},
         {"word": {"surface": "袋叩き", "reading": "ふくろだたき"}, "kanji": letters}),
        ("kanji_meaning", {"kanji": ["叩"]}, {"char": "叩", "words": examples}),
        ("check_words", {"word": [word_id]}, {"kanji": None, "words": []}),
    ]
    with engine.begin() as connection:
        for kind, target, payload in rows:
            connection.execute(insert(old_task).values(
                kind=kind, origin="넣기", status="대기", attempts=0, tokens=0,
                created_at="2026-11-01 00:00:00.000000", target=target, input=payload,
            ))

    command.upgrade(config, "head")
    command.upgrade(config, "head")
    with Session(engine) as session:
        reading, meaning, check = session.scalars(select(Task).order_by(Task.id))
        assert reading.input == {"words": [
            {"ref": 1, "surface": "袋叩き", "reading": "ふくろだたき", "kanji": letters},
        ]}
        assert meaning.input == {"kanji": [{"char": "叩", "korean": [], "words": examples}]}
        assert check.input == {"kanji": None, "words": []}
        # 옮긴 작업을 지금의 검사와 넣기가 그대로 받는다.
        from yomori.agent.kinds import HANDLERS

        answer = {"words": [{"ref": 1, "types": [{"char": "袋", "type": "훈독"}, {"char": "叩", "type": "훈독"}], "unsure": False}]}
        HANDLERS["reading_type"].check(reading, answer)
        HANDLERS["reading_type"].apply(session, reading, answer)
        HANDLERS["kanji_meaning"].check(meaning, {"meanings": [{"char": "叩", "meaning": "두드릴 고", "unsure": False}]})
        assert [link.reading_type for link in session.scalars(select(WordKanji).order_by(WordKanji.position))] == ["훈독", "훈독"]

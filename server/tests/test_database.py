from datetime import datetime, timedelta, timezone
from shutil import copyfile

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata, render_python_code
from alembic.migration import MigrationContext
from alembic.operations.ops import AddColumnOp, UpgradeOps
from alembic.runtime.environment import EnvironmentContext
from alembic.script import ScriptDirectory
from sqlalchemy import Column, func, inspect, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from conftest import SERVER, TABLES


def test_migration_matches_models_and_downgrades(database):
    from yomori.db import Base

    config, engine = database
    assert set(inspect(engine).get_table_names()) == TABLES | {"alembic_version"}
    with engine.connect() as connection:
        context = MigrationContext.configure(connection, opts={"compare_server_default": True})
        assert compare_metadata(context, Base.metadata) == []
        assert all(table.dialect_options["sqlite"]["autoincrement"] for table in Base.metadata.tables.values())
        assert set(connection.exec_driver_sql(
            "SELECT name FROM sqlite_schema WHERE type = 'table' AND sql LIKE '%AUTOINCREMENT%'"
        ).scalars()) == TABLES
    command.downgrade(config, "base")
    assert inspect(engine).get_table_names() == ["alembic_version"]


def test_batch_migration_preserves_word_references(database, tmp_path):
    from yomori.models import Intake, Word, WordGloss

    config, engine = database
    with Session(engine) as session:
        word = Word(surface="明日", reading="あす", source="책")
        intake = Intake(surface="明日", status="진행 중", word=word)
        session.add_all([intake, WordGloss(word=word, position=1, gloss="내일", written_by="옮겨 적음")])
        session.commit()
        word_id, intake_id = word.id, intake.id

    versions = tmp_path / "versions"
    versions.mkdir()
    for path in (SERVER / "alembic/versions").glob("*.py"):
        copyfile(path, versions / path.name)
    head = ScriptDirectory.from_config(config).get_current_head()
    revision = f"{int(head) + 1:04d}"
    (versions / f"{revision}_batch.py").write_text(f"""\
import sqlalchemy as sa
from alembic import op

revision = {revision!r}
down_revision = {head!r}


def upgrade():
    with op.batch_alter_table("word", recreate="always") as batch_op:
        batch_op.add_column(sa.Column("extra", sa.String()))
""", encoding="utf-8")
    config.set_main_option("version_locations", str(versions))
    command.upgrade(config, "head")

    assert "extra" in {column["name"] for column in inspect(engine).get_columns("word")}
    with Session(engine) as session:
        assert (
            session.scalar(select(func.count()).select_from(WordGloss)),
            session.get(Intake, intake_id).word_id,
        ) == (1, word_id)


def test_autogenerate_renders_utc_datetime(database):
    from yomori.db import UTCDateTime

    config, _ = database
    script = ScriptDirectory.from_config(config)

    def check_rendering(_revision, context):
        code = render_python_code(
            UpgradeOps([AddColumnOp("word", Column("checked_at", UTCDateTime()))]),
            render_item=context.opts.get("render_item"),
        )
        assert "sa.DateTime(timezone=True)" in code
        return []

    with EnvironmentContext(config, script, fn=check_rendering):
        script.run_env()


def test_word_id_is_not_reused_after_delete(session):
    from yomori.models import Word

    first = Word(surface="明日", reading="あす", source="책")
    session.add(first)
    session.commit()
    first_id = first.id
    session.delete(first)
    session.commit()

    second = Word(surface="明日", reading="あす", source="책")
    session.add(second)
    session.commit()
    assert second.id != first_id


def test_environment_settings_are_read_each_time(tmp_path, monkeypatch):
    from yomori.config import get_settings

    path = tmp_path / "first"
    monkeypatch.setenv("YOMORI_DATA_DIR", str(path))
    monkeypatch.delenv("YOMORI_HOST", raising=False)
    monkeypatch.delenv("YOMORI_PORT", raising=False)
    settings = get_settings()
    assert settings.data_dir == path and path.is_dir()
    assert settings.host == "127.0.0.1"
    assert settings.port == 8710

    monkeypatch.setenv("YOMORI_DATA_DIR", str(tmp_path / "%2"))
    monkeypatch.setenv("YOMORI_PORT", "8711")
    settings = get_settings()
    assert settings.data_dir == tmp_path / "%2"
    assert settings.port == 8711


def test_common_fields_and_update(session):
    from yomori.db import Base
    from yomori.models import Kanji

    for name in TABLES:
        columns = Base.metadata.tables[name].c
        common = {"edited", "created_at", "updated_at"} & set(columns.keys())
        if name in {"quiz_tally", "review_state", "review_setting"}:
            assert common == {"updated_at"}
        elif name in {"run", "task", "intake", "suggested_category", "token_use", "fix", "quiz_miss",
                      "recommendation", "recommendation_item", "review_new_word", "tool_call", "judgment",
                      "task_attempt", "agent_event", "word_outside"}:
            assert common == ({"created_at"} if name in {
                "task", "intake", "fix", "quiz_miss", "recommendation", "tool_call", "judgment", "agent_event",
                "word_outside",
            } else set())
        else:
            assert common == {"edited", "created_at", "updated_at"}
        review = {"needs_review", "review_note"} & set(columns.keys())
        assert review == ({"needs_review", "review_note"} if name in {"kanji", "word", "grammar_note", "grammar_item"} else set())

    before = datetime.now(timezone.utc)
    kanji = Kanji(char="明", status="등록", book_id="0001")
    session.add(kanji)
    session.commit()
    assert not kanji.edited and not kanji.needs_review
    assert kanji.review_note is None
    assert kanji.book_id == "0001"
    assert before <= kanji.created_at <= kanji.updated_at
    original_update = kanji.updated_at
    kanji.meaning = "밝을 명"
    session.commit()
    assert kanji.updated_at > original_update
    assert not kanji.edited


def test_workflow_defaults_and_utc(session):
    from yomori.models import Intake, Run, SuggestedCategory, Task

    started = datetime(2026, 11, 29, 11, tzinfo=timezone(timedelta(hours=9)))
    run = Run(started_at=started)
    task = Task(kind="새 작업", input={"word": 1}, origin="넣기", run=run)
    intake = Intake(surface="勘案", in_dict=True, status="진행 중")
    suggestion = SuggestedCategory(name="요리", examples=["煮る"])
    session.add_all([task, intake, suggestion])
    session.commit()

    assert run.started_at.isoformat() == "2026-11-29T02:00:00+00:00"
    assert (run.created, run.updated, run.skipped, run.tokens) == (0, 0, 0, 0)
    assert (task.status, task.attempts, task.tokens) == ("대기", 0, 0)
    assert task.target is None and task.output is None
    assert intake.categories == []
    assert suggestion.status == "대기"


@pytest.mark.parametrize(
    ("model_name", "fields"),
    [
        ("Kanji", {"char": "明", "status": "등록"}),
        ("KanjiReading", {"kanji_id": 1, "kind": "음", "reading": "めい"}),
        ("Word", {"surface": "明日", "reading": "あす", "source": "책"}),
        ("WordGloss", {"word_id": 1, "position": 1, "gloss": "(날이) 밝다", "written_by": "옮겨 적음"}),
        ("Category", {"name": "학교"}),
        ("Memo", {"slug": "かたい", "original": "내용"}),
        ("WordKanji", {"word_id": 1, "kanji_id": 1, "position": 1}),
        ("WordCategory", {"word_id": 1, "category_id": 1, "assigned_by": "나"}),
        ("MemoLink", {"memo_id": 1, "word_id": 1, "linked_by": "카드 링크"}),
        ("MemoLink", {"memo_id": 1, "kanji_id": 1, "linked_by": "다루는 것"}),
        ("SuggestedCategory", {"name": "학교", "examples": ["工場"]}),
    ],
)
def test_duplicate_is_rejected(session, model_name, fields):
    from yomori import models

    parents = [
        models.Kanji(char="日", status="등록"),
        models.Word(surface="明日", reading="あした", source="책"),
        models.Category(name="기타"),
        models.Memo(slug="あす", original="내용"),
    ]
    session.add_all(parent for parent in parents if type(parent).__name__ != model_name)
    session.flush()

    model = getattr(models, model_name)
    session.add(model(**fields))
    session.flush()
    if model_name == "WordGloss":
        fields = {**fields, "gloss": "밝다", "position": 2}
    session.add(model(**fields))
    with pytest.raises(IntegrityError, match="UNIQUE constraint"):
        session.flush()


def test_word_relation_orders_ids_and_rejects_reversed_duplicate(session):
    from yomori.models import Word, WordRelation

    first = Word(surface="説明", reading="せつめい", source="책")
    second = Word(surface="解説", reading="かいせつ", source="책")
    session.add_all([first, second])
    relation = WordRelation(word_a=second, word_b=first, kind="유의", created_by="나")
    session.add(relation)
    session.flush()
    assert (relation.word_a_id, relation.word_b_id) == (first.id, second.id)
    assert (relation.word_a, relation.word_b) == (first, second)

    relation.word_a, relation.word_b = second, first
    session.flush()
    assert (relation.word_a_id, relation.word_b_id) == (first.id, second.id)
    assert (relation.word_a, relation.word_b) == (first, second)

    session.add(WordRelation(word_a_id=second.id, word_b_id=first.id, kind="동의", created_by="나"))
    session.flush()
    session.add(WordRelation(word_a=first, word_b=second, kind="유의", created_by="나"))
    with pytest.raises(IntegrityError, match="UNIQUE constraint"):
        session.flush()


def test_word_relation_rejects_self_relation(session):
    from yomori.models import Word, WordRelation

    word = Word(surface="説明", reading="せつめい", source="책")
    session.add(WordRelation(word_a=word, word_b=word, kind="유의", created_by="나"))
    with pytest.raises(IntegrityError, match="CHECK constraint"):
        session.flush()


@pytest.mark.parametrize("with_both", [True, False])
def test_memo_link_requires_one_target(session, with_both):
    from yomori.models import Kanji, Memo, MemoLink, Word

    link = MemoLink(memo=Memo(slug="メモ", original=""), linked_by="카드 링크")
    if with_both:
        link.kanji = Kanji(char="明", status="등록")
        link.word = Word(surface="明日", reading="あした", source="책")
    session.add(link)
    with pytest.raises(IntegrityError, match="CHECK constraint"):
        session.flush()


@pytest.mark.parametrize(
    ("char", "status"), [("明", "없는값"), ("明日", "등록")]
)
def test_kanji_checks(session, char, status):
    from yomori.models import Kanji

    session.add(Kanji(char=char, status=status))
    with pytest.raises(IntegrityError, match="CHECK constraint"):
        session.flush()


def test_foreign_key_delete_actions(session):
    from yomori.models import Intake, Kanji, KanjiReading, Task

    kanji = Kanji(char="明", status="등록")
    reading = KanjiReading(kanji=kanji, kind="음", reading="めい")
    intake = Intake(surface="勘案", in_dict=True, status="진행 중")
    task = Task(kind="write_gloss", input={}, origin="화면 입력", intake=intake)
    session.add_all([reading, task])
    session.commit()
    reading_id, task_id = reading.id, task.id
    session.delete(kanji)
    session.delete(intake)
    session.commit()

    assert session.get(KanjiReading, reading_id) is None
    assert session.get(Task, task_id).intake_id is None


@pytest.mark.parametrize(
    ("gloss", "key"),
    [
        ("(날이) 밝다", "밝다"),
        ("  뜻（보충 (안쪽)） \t 하나 ", "뜻 하나"),
        (" （날이  밝다） ", "（날이 밝다）"),
        ("뜻(보충", "뜻(보충"),
        ("뜻（보충）과(설명)표현", "뜻과표현"),
    ],
)
def test_make_gloss_key(gloss, key):
    from yomori.models import make_gloss_key

    assert make_gloss_key(gloss) == key


def test_gloss_key_is_recalculated_on_insert_and_update(session):
    from yomori.models import Word, WordGloss

    word = Word(surface="明ける", reading="あける", source="책")
    gloss = WordGloss(word=word, position=1, gloss="(날이) 밝다", gloss_key="다른 값", written_by="옮겨 적음")
    session.add(gloss)
    session.flush()
    assert gloss.gloss_key == "밝다"
    gloss.gloss = "（동이）트다"
    session.flush()
    assert gloss.gloss_key == "트다"
    gloss.gloss_key = "틀린 값"
    session.flush()
    assert gloss.gloss_key == "트다"

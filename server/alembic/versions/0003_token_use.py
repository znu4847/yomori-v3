"""작업을 시도할 때마다 쓴 토큰을 적는 표를 만든다. 옛 모양의 작업을 묶음의 모양으로 옮긴다."""

import json

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "token_use",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("task_id", sa.Integer(), nullable=True),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("tokens", sa.Integer(), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["task_id"], ["task.id"], name=op.f("fk_token_use_task_id_task"), ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_token_use")),
        sqlite_autoincrement=True,
    )
    op.create_index(op.f("ix_token_use_used_at"), "token_use", ["used_at"])

    # `reading_type`과 `kanji_meaning`의 입력이 하나짜리에서 묶음으로 바뀌었다.
    # 이미 쌓여 있는 작업을 하나짜리 묶음으로 옮겨, 큐와 넣기가 같은 모양만 다루게 한다.
    connection = op.get_bind()
    rows = connection.execute(sa.text(
        "SELECT id, kind, input FROM task WHERE kind IN ('reading_type', 'kanji_meaning')"
    )).all()
    for task_id, kind, raw in rows:
        value = json.loads(raw)
        if kind == "reading_type" and "word" in value:
            value = {"words": [{"ref": 1, **value["word"], "kanji": value["kanji"]}]}
        elif kind == "kanji_meaning" and "char" in value:
            value = {"kanji": [{"char": value["char"], "korean": [], "words": value["words"]}]}
        else:
            continue
        connection.execute(
            sa.text("UPDATE task SET input = :input WHERE id = :id"),
            {"input": json.dumps(value, ensure_ascii=False), "id": task_id},
        )


def downgrade() -> None:
    # 묶음을 하나짜리로 되돌리지 않는다. 이 버전 아래의 코드는 큐를 받아 가지 않는다.
    op.drop_index(op.f("ix_token_use_used_at"), table_name="token_use")
    op.drop_table("token_use")

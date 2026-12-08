"""오늘의 복습의 설정(새 단어의 수, 하루 상한), 그날 들인 새 단어, 복습 상태의 "기한이 된 채로 마지막에 푼 날".

설정은 한 줄뿐이고 기본은 새 단어 10개, 하루 상한 50개다.
"""
from datetime import datetime, timezone

import sqlalchemy as sa
from alembic import op

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "review_setting",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("new_per_day", sa.Integer(), server_default="10", nullable=False),
        sa.Column("daily_cap", sa.Integer(), server_default="50", nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("new_per_day BETWEEN 0 AND 100", name=op.f("ck_review_setting_new_per_day")),
        sa.CheckConstraint("daily_cap BETWEEN 1 AND 500", name=op.f("ck_review_setting_daily_cap")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_review_setting")),
        sqlite_autoincrement=True,
    )
    op.create_table(
        "review_new_word",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("word_id", sa.Integer(), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.ForeignKeyConstraint(
            ["word_id"], ["word.id"], name=op.f("fk_review_new_word_word_id_word"), ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_review_new_word")),
        sa.UniqueConstraint("word_id", "day", name=op.f("uq_review_new_word_word_id_day")),
        sqlite_autoincrement=True,
    )
    op.create_index(op.f("ix_review_new_word_word_id"), "review_new_word", ["word_id"])
    op.create_index(op.f("ix_review_new_word_day"), "review_new_word", ["day"])
    op.add_column("review_state", sa.Column("reviewed_on", sa.Date(), nullable=True))
    op.create_index(op.f("ix_review_state_reviewed_on"), "review_state", ["reviewed_on"])

    table = sa.table(
        "review_setting", sa.column("id", sa.Integer), sa.column("new_per_day", sa.Integer),
        sa.column("daily_cap", sa.Integer), sa.column("updated_at", sa.DateTime),
    )
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    op.bulk_insert(table, [{"id": 1, "new_per_day": 10, "daily_cap": 50, "updated_at": now}])


def downgrade() -> None:
    op.drop_index(op.f("ix_review_state_reviewed_on"), table_name="review_state")
    with op.batch_alter_table("review_state", table_kwargs={"sqlite_autoincrement": True}) as batch:
        batch.drop_column("reviewed_on")
    op.drop_index(op.f("ix_review_new_word_day"), table_name="review_new_word")
    op.drop_index(op.f("ix_review_new_word_word_id"), table_name="review_new_word")
    op.drop_table("review_new_word")
    op.drop_table("review_setting")

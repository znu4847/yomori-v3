"""추천의 기록. 추천을 한 번 받은 것과 받은 추천 하나씩이다."""

import sqlalchemy as sa
from alembic import op

revision = "0010"
# 0008은 21(표현), 0009는 22(퀴즈)의 것이다. 머지할 때 관리 세션이 잇는다.
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "recommendation",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("seed_key", sa.String(), nullable=False),
        sa.Column("seeds", sa.JSON(none_as_null=True), nullable=False),
        sa.Column("task_id", sa.Integer(), nullable=True),
        sa.Column("dropped", sa.JSON(none_as_null=True), server_default="[]", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["task_id"], ["task.id"], name=op.f("fk_recommendation_task_id_task"), ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_recommendation")),
        sqlite_autoincrement=True,
    )
    op.create_index(op.f("ix_recommendation_seed_key"), "recommendation", ["seed_key"], unique=False)
    op.create_table(
        "recommendation_item",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("recommendation_id", sa.Integer(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("surface", sa.String(), nullable=False),
        sa.Column("reading", sa.String(), nullable=False),
        sa.Column("glosses", sa.JSON(none_as_null=True), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("registered_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("word_id", sa.Integer(), nullable=True),
        sa.Column("intake_id", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(
            ["intake_id"], ["intake.id"], name=op.f("fk_recommendation_item_intake_id_intake"), ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["recommendation_id"], ["recommendation.id"],
            name=op.f("fk_recommendation_item_recommendation_id_recommendation"), ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["word_id"], ["word.id"], name=op.f("fk_recommendation_item_word_id_word"), ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_recommendation_item")),
        sa.UniqueConstraint("recommendation_id", "position", name=op.f("uq_recommendation_item_recommendation_id_position")),
        sqlite_autoincrement=True,
    )


def downgrade() -> None:
    op.drop_table("recommendation_item")
    op.drop_index(op.f("ix_recommendation_seed_key"), table_name="recommendation")
    op.drop_table("recommendation")

"""퀴즈에서 틀린 답을 남기는 표를 만든다."""

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

TYPES = ("reading", "meaning", "surface", "category", "synonym", "antonym")


def upgrade() -> None:
    op.create_table(
        "quiz_miss",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("word_id", sa.Integer(), nullable=False),
        sa.Column("type", sa.Enum(*TYPES, name="type", native_enum=False, create_constraint=True), nullable=False),
        sa.Column("picked", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["word_id"], ["word.id"], name=op.f("fk_quiz_miss_word_id_word"), ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_quiz_miss")),
        sqlite_autoincrement=True,
    )
    op.create_index(op.f("ix_quiz_miss_word_id"), "quiz_miss", ["word_id"])


def downgrade() -> None:
    op.drop_index(op.f("ix_quiz_miss_word_id"), table_name="quiz_miss")
    op.drop_table("quiz_miss")

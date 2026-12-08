"""퀴즈의 기록. 유형마다 단어마다 푼 수와 맞힌 수, 다시 맞힌 틀린 답의 표시, 새 유형 셋."""

import sqlalchemy as sa
from alembic import op

revision = "0009"
# 0008은 21(표현 노트)의 것이다. 머지할 때 관리 세션이 잇는다.
down_revision = "0008"
branch_labels = None
depends_on = None

OLD = ("reading", "meaning", "surface", "category", "synonym", "antonym")
NEW = (*OLD, "kanji", "blank", "underline")


def _type(values: tuple[str, ...]) -> sa.Enum:
    return sa.Enum(*values, name="type", native_enum=False, create_constraint=True)


def upgrade() -> None:
    with op.batch_alter_table("quiz_miss", recreate="always", table_kwargs={"sqlite_autoincrement": True}) as batch:
        batch.alter_column("type", existing_type=_type(OLD), type_=_type(NEW), existing_nullable=False)
        batch.add_column(sa.Column("cleared", sa.Boolean(), server_default=sa.false(), nullable=False))
    op.create_table(
        "quiz_tally",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("word_id", sa.Integer(), nullable=False),
        sa.Column("type", _type(NEW), nullable=False),
        sa.Column("asked", sa.Integer(), server_default="0", nullable=False),
        sa.Column("right", sa.Integer(), server_default="0", nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["word_id"], ["word.id"], name=op.f("fk_quiz_tally_word_id_word"), ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_quiz_tally")),
        sa.UniqueConstraint("word_id", "type", name=op.f("uq_quiz_tally_word_id_type")),
        sqlite_autoincrement=True,
    )
    op.create_index(op.f("ix_quiz_tally_word_id"), "quiz_tally", ["word_id"])


def downgrade() -> None:
    op.drop_index(op.f("ix_quiz_tally_word_id"), table_name="quiz_tally")
    op.drop_table("quiz_tally")
    op.execute(sa.text("DELETE FROM quiz_miss WHERE type IN ('kanji', 'blank', 'underline')"))
    with op.batch_alter_table("quiz_miss", recreate="always", table_kwargs={"sqlite_autoincrement": True}) as batch:
        batch.drop_column("cleared")
        batch.alter_column("type", existing_type=_type(NEW), type_=_type(OLD), existing_nullable=False)

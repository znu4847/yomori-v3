"""예문의 표를 만든다. 단어마다 하나다."""

import sqlalchemy as sa
from alembic import op

revision = "0007"
# 0005는 16(퀴즈), 0006은 17(한자 관계)의 것이다. 머지할 때 관리 세션이 잇는다.
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "example",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("word_id", sa.Integer(), nullable=False),
        sa.Column("sentence", sa.Text(), nullable=False),
        sa.Column("reading", sa.Text(), nullable=False),
        sa.Column("korean", sa.Text(), nullable=False),
        sa.Column("form", sa.Text(), nullable=False),
        sa.Column(
            "written_by", sa.Enum("에이전트", "나", name="written_by", native_enum=False, create_constraint=True),
            nullable=False,
        ),
        sa.Column("unsure", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("source_hash", sa.String(), nullable=True),
        sa.Column("edited", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["word_id"], ["word.id"], name=op.f("fk_example_word_id_word"), ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_example")),
        sa.UniqueConstraint("word_id", name=op.f("uq_example_word_id")),
        sqlite_autoincrement=True,
    )


def downgrade() -> None:
    op.drop_table("example")

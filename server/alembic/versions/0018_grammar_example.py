"""문형의 예문(40). 에이전트가 쓰고 따로 다시 본다."""

import sqlalchemy as sa
from alembic import op

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "grammar_example",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("item_id", sa.Integer(), nullable=False),
        sa.Column("sentence", sa.Text(), nullable=False),
        sa.Column("pieces", sa.JSON(), nullable=False),
        sa.Column("korean", sa.Text(), nullable=False),
        sa.Column(
            "written_by", sa.Enum("에이전트", "나", name="written_by", native_enum=False, create_constraint=True),
            nullable=False,
        ),
        sa.Column("unsure", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("unsure_reason", sa.Text(), nullable=True),
        sa.Column("checked", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("source_hash", sa.String(), nullable=True),
        sa.Column("edited", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["item_id"], ["grammar_item.id"], name=op.f("fk_grammar_example_item_id_grammar_item"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_grammar_example")),
        sqlite_autoincrement=True,
    )
    op.create_index(op.f("ix_grammar_example_item_id"), "grammar_example", ["item_id"])


def downgrade() -> None:
    op.drop_index(op.f("ix_grammar_example_item_id"), table_name="grammar_example")
    op.drop_table("grammar_example")

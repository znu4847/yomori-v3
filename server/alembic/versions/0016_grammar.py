"""문법 노트. 노트와 문형의 표를 만들고, 고칠 후보의 대상에 문형과 노트를, 칸에 "문형"을 더한다(38)."""

from contextlib import contextmanager

import sqlalchemy as sa
from alembic import op

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None

OLD_FIELD = ("읽기", "뜻", "표기", "줄", "그 밖", "붙는 꼴", "예문")
NEW_FIELD = (*OLD_FIELD, "문형")
OLD_TARGET = "(kanji_id IS NULL) != (word_id IS NULL)"
NEW_TARGET = (
    "(kanji_id IS NOT NULL) + (word_id IS NOT NULL)"
    " + (grammar_item_id IS NOT NULL) + (grammar_note_id IS NOT NULL) = 1"
)
TARGETS = (("grammar_item_id", "grammar_item"), ("grammar_note_id", "grammar_note"))


@contextmanager
def recreated(table: str):
    """표를 다시 만들어도 id의 높은 물(`sqlite_sequence`)을 지킨다. 지운 후보의 id를 다시 쓰지 않게 한다."""
    connection = op.get_bind()
    seq = connection.execute(sa.text("SELECT seq FROM sqlite_sequence WHERE name = :name"), {"name": table}).scalar()
    with op.batch_alter_table(table, recreate="always", table_kwargs={"sqlite_autoincrement": True}) as batch:
        yield batch
    if seq is not None:
        connection.execute(
            sa.text("UPDATE sqlite_sequence SET seq = max(seq, :seq) WHERE name = :name"), {"seq": seq, "name": table},
        )


def field(options: tuple[str, ...]) -> sa.Enum:
    return sa.Enum(*options, name="field", native_enum=False, create_constraint=True)


def upgrade() -> None:
    op.create_table(
        "grammar_note",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("file", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("source_hash", sa.String(), nullable=False),
        sa.Column("needs_review", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("review_note", sa.Text(), nullable=True),
        sa.Column("edited", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_grammar_note")),
        sa.UniqueConstraint("file", name=op.f("uq_grammar_note_file")),
        sqlite_autoincrement=True,
    )
    op.create_table(
        "grammar_item",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("note_id", sa.Integer(), nullable=False),
        sa.Column("theme", sa.Text(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("line", sa.Integer(), nullable=False),
        sa.Column("pattern", sa.Text(), nullable=False),
        sa.Column("meaning", sa.Text(), nullable=False),
        sa.Column("checked_hash", sa.String(), nullable=True),
        sa.Column("needs_review", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("review_note", sa.Text(), nullable=True),
        sa.Column("edited", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["note_id"], ["grammar_note.id"], name=op.f("fk_grammar_item_note_id_grammar_note"), ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_grammar_item")),
        sa.UniqueConstraint("note_id", "pattern", name=op.f("uq_grammar_item_note_id_pattern")),
        sqlite_autoincrement=True,
    )
    op.create_index(op.f("ix_grammar_item_note_id"), "grammar_item", ["note_id"])

    with recreated("fix") as batch:
        for column, table in TARGETS:
            batch.add_column(sa.Column(column, sa.Integer(), nullable=True))
            batch.create_foreign_key(
                op.f(f"fk_fix_{column}_{table}"), table, [column], ["id"], ondelete="CASCADE",
            )
            batch.create_index(op.f(f"ix_fix_{column}"), [column])
        batch.drop_constraint(op.f("ck_fix_one_target"), type_="check")
        batch.create_check_constraint(op.f("ck_fix_one_target"), NEW_TARGET)
        batch.alter_column("field", type_=field(NEW_FIELD), existing_type=field(OLD_FIELD), existing_nullable=False)


def downgrade() -> None:
    # 문법의 후보는 예전 표에 둘 자리가 없다. 지운다.
    op.execute("DELETE FROM fix WHERE grammar_item_id IS NOT NULL OR grammar_note_id IS NOT NULL OR field = '문형'")
    with recreated("fix") as batch:
        batch.alter_column("field", type_=field(OLD_FIELD), existing_type=field(NEW_FIELD), existing_nullable=False)
        batch.drop_constraint(op.f("ck_fix_one_target"), type_="check")
        batch.create_check_constraint(op.f("ck_fix_one_target"), OLD_TARGET)
        for column, table in TARGETS:
            batch.drop_index(op.f(f"ix_fix_{column}"))
            batch.drop_constraint(op.f(f"fk_fix_{column}_{table}"), type_="foreignkey")
            batch.drop_column(column)
    op.drop_index(op.f("ix_grammar_item_note_id"), table_name="grammar_item")
    op.drop_table("grammar_item")
    op.drop_table("grammar_note")

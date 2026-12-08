"""v3: 넣기와 작업의 방식(v2, A, B), 지시문의 판, 도구 호출 기록, 판정."""

import sqlalchemy as sa
from alembic import op

revision = "0020"
down_revision = "0019"
branch_labels = None
depends_on = None

MODES = ("v2", "A", "B")


def mode_column() -> sa.Column:
    return sa.Column(
        "mode", sa.Enum(*MODES, name="mode", native_enum=False, create_constraint=True),
        server_default="v2", nullable=False,
    )


def upgrade() -> None:
    with op.batch_alter_table("run", table_kwargs={"sqlite_autoincrement": True}) as batch:
        batch.add_column(mode_column())
    with op.batch_alter_table("task", table_kwargs={"sqlite_autoincrement": True}) as batch:
        batch.add_column(mode_column())
        batch.add_column(sa.Column("prompt_version", sa.String(), nullable=True))
    op.create_table(
        "tool_call",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("task_id", sa.Integer(), sa.ForeignKey("task.id", ondelete="CASCADE"), nullable=False),
        sa.Column("tool", sa.String(), nullable=False),
        sa.Column("arguments", sa.JSON(none_as_null=True), nullable=False),
        sa.Column("ok", sa.Boolean(), nullable=False),
        sa.Column("message", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sqlite_autoincrement=True,
    )
    op.create_index("ix_tool_call_task_id", "tool_call", ["task_id"])
    op.create_table(
        "judgment",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("run_id", sa.Integer(), sa.ForeignKey("run.id", ondelete="CASCADE"), nullable=False),
        sa.Column("target", sa.Enum("fix", "relation", "example", name="target", native_enum=False,
                                    create_constraint=True), nullable=False),
        sa.Column("target_id", sa.Integer(), nullable=False),
        sa.Column("verdict", sa.Enum("맞음", "틀림", name="verdict", native_enum=False, create_constraint=True),
                  nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("run_id", "target", "target_id"),
        sqlite_autoincrement=True,
    )


def downgrade() -> None:
    op.drop_table("judgment")
    op.drop_index("ix_tool_call_task_id", table_name="tool_call")
    op.drop_table("tool_call")
    with op.batch_alter_table("task", table_kwargs={"sqlite_autoincrement": True}) as batch:
        batch.drop_column("prompt_version")
        batch.drop_constraint("mode", type_="check")
        batch.drop_column("mode")
    with op.batch_alter_table("run", table_kwargs={"sqlite_autoincrement": True}) as batch:
        batch.drop_constraint("mode", type_="check")
        batch.drop_column("mode")

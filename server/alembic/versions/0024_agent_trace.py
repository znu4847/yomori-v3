"""v3 에이전트 흐름: 작업의 시도(`task_attempt`), 흐름의 줄(`agent_event`), 도구 호출의 결과와 이음."""

import sqlalchemy as sa
from alembic import op

revision = "0024"
down_revision = "0023"
branch_labels = None
depends_on = None

EVENT_TYPE = sa.Enum(
    "prompt", "speech", "call", "result", "refused", "final", "error",
    name="type", native_enum=False, create_constraint=True,
)


def upgrade() -> None:
    with op.batch_alter_table("tool_call", table_kwargs={"sqlite_autoincrement": True}) as batch:
        batch.add_column(sa.Column("attempt", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("result", sa.JSON(none_as_null=True), nullable=True))
        batch.add_column(sa.Column("call_id", sa.String(), nullable=True))
    op.create_table(
        "task_attempt",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("task_id", sa.Integer(), sa.ForeignKey("task.id", ondelete="CASCADE"), nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("outcome", sa.String(), nullable=True),
        sa.Column("seen_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("tokens", sa.Integer(), nullable=True),
        sa.UniqueConstraint("task_id", "number"),
        sqlite_autoincrement=True,
    )
    op.create_index("ix_task_attempt_task_id", "task_attempt", ["task_id"])
    op.create_table(
        "agent_event",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("task_id", sa.Integer(), sa.ForeignKey("task.id", ondelete="CASCADE"), nullable=False),
        sa.Column("attempt", sa.Integer(), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("key", sa.String(), nullable=False),
        sa.Column("type", EVENT_TYPE, nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("tokens", sa.Integer(), nullable=True),
        sa.Column("text", sa.Text(), nullable=True),
        sa.Column("call_id", sa.String(), nullable=True),
        sa.Column("tool", sa.String(), nullable=True),
        sa.Column("arguments", sa.JSON(none_as_null=True), nullable=True),
        sa.Column("message", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("task_id", "seq"),
        sa.UniqueConstraint("task_id", "key"),
        sqlite_autoincrement=True,
    )
    op.create_index("ix_agent_event_task_id", "agent_event", ["task_id"])


def downgrade() -> None:
    op.drop_index("ix_agent_event_task_id", table_name="agent_event")
    op.drop_table("agent_event")
    op.drop_index("ix_task_attempt_task_id", table_name="task_attempt")
    op.drop_table("task_attempt")
    with op.batch_alter_table("tool_call", table_kwargs={"sqlite_autoincrement": True}) as batch:
        batch.drop_column("call_id")
        batch.drop_column("result")
        batch.drop_column("attempt")

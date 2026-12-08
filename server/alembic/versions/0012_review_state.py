"""복습 상태(간격 반복). 단어마다 단계와 다음 복습 날이다.

이미 퀴즈에서 푼 단어(`quiz_tally`에 줄이 있는 단어)는 0단계로 들인다. 기한은 마지막으로 푼 날의 다음 날이다.
날은 서버 기기의 시간대로 센다.
"""
from datetime import datetime, timedelta, timezone

import sqlalchemy as sa
from alembic import op

revision = "0012"
# 0011은 같은 때에 도는 다른 변경의 것이다. 머지할 때 관리 세션이 잇는다.
down_revision = "0011"
branch_labels = None
depends_on = None


def _local_day(value) -> datetime:
    """저장된 UTC 시각(글이나 datetime)을 서버의 시간대의 날로."""
    if isinstance(value, str):
        value = datetime.fromisoformat(value)
    return value.replace(tzinfo=timezone.utc).astimezone().date()


def upgrade() -> None:
    op.create_table(
        "review_state",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("word_id", sa.Integer(), nullable=False),
        sa.Column("stage", sa.Integer(), server_default="0", nullable=False),
        sa.Column("due", sa.Date(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["word_id"], ["word.id"], name=op.f("fk_review_state_word_id_word"), ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_review_state")),
        sa.UniqueConstraint("word_id", name=op.f("uq_review_state_word_id")),
        sqlite_autoincrement=True,
    )
    op.create_index(op.f("ix_review_state_due"), "review_state", ["due"])

    connection = op.get_bind()
    rows = connection.execute(sa.text("SELECT word_id, MAX(updated_at) FROM quiz_tally GROUP BY word_id")).all()
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    table = sa.table(
        "review_state", sa.column("word_id", sa.Integer), sa.column("stage", sa.Integer), sa.column("due", sa.Date),
        sa.column("updated_at", sa.DateTime),
    )
    states = []
    for word_id, last in rows:
        day = _local_day(last)
        states.append({"word_id": word_id, "stage": 0, "due": day + timedelta(days=1), "updated_at": now})
    if states:
        op.bulk_insert(table, states)


def downgrade() -> None:
    op.drop_index(op.f("ix_review_state_due"), table_name="review_state")
    op.drop_table("review_state")

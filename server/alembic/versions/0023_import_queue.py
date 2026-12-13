"""v3 노트 넣기: 화면에서 넣은 노트(이름, 형식, 글, 판별 확률)와 넣기의 줄. 줄에 선 넣기는 시작한 때가 비어 있다."""

import sqlalchemy as sa
from alembic import op

revision = "0023"
down_revision = "0022"
branch_labels = None
depends_on = None


def enum(name: str, *options: str) -> sa.Enum:
    return sa.Enum(*options, name=name, native_enum=False, create_constraint=True)


def upgrade() -> None:
    with op.batch_alter_table("run", table_kwargs={"sqlite_autoincrement": True}) as batch:
        batch.alter_column("started_at", existing_type=sa.DateTime(timezone=True), nullable=True)
        batch.add_column(sa.Column(
            "source", enum("source", "file", "paste", "folder"), nullable=False, server_default="folder",
        ))
        batch.add_column(sa.Column("note", sa.String(), nullable=True))
        batch.add_column(sa.Column("format", enum("format", "kanji_card", "vocab", "expression"), nullable=True))
        batch.add_column(sa.Column("note_text", sa.Text(), nullable=True))
        batch.add_column(sa.Column("note_words", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("probabilities", sa.JSON(none_as_null=True), nullable=True))
        batch.add_column(sa.Column("queue", enum("queue", "queued", "started", "canceled"), nullable=True))
        batch.add_column(sa.Column("queued_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    # 시작하지 않은 넣기(대기, 취소)는 시작한 때가 없어 예전 표에 둘 수 없다. 지운다
    op.execute("DELETE FROM run WHERE started_at IS NULL")
    with op.batch_alter_table("run", table_kwargs={"sqlite_autoincrement": True}) as batch:
        for name in ("queue", "format", "source"):
            batch.drop_constraint(name, type_="check")
        for column in ("queued_at", "queue", "probabilities", "note_words", "note_text", "format", "note", "source"):
            batch.drop_column(column)
        batch.alter_column("started_at", existing_type=sa.DateTime(timezone=True), nullable=False)

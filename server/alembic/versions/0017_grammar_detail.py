"""문법 문형의 한자 표기와 후리가나(39). 에이전트가 내고 사전으로 확인한 것과 그때의 문형의 지문."""

import sqlalchemy as sa
from alembic import op

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("grammar_item", table_kwargs={"sqlite_autoincrement": True}) as batch:
        batch.add_column(sa.Column("kanji_forms", sa.JSON(), nullable=True))
        batch.add_column(sa.Column("furigana", sa.JSON(), nullable=True))
        batch.add_column(sa.Column("detail_hash", sa.String(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("grammar_item", table_kwargs={"sqlite_autoincrement": True}) as batch:
        batch.drop_column("detail_hash")
        batch.drop_column("furigana")
        batch.drop_column("kanji_forms")

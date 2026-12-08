"""문형의 체크(44). 익숙하지 않은 문형에 표시를 두고 문법 페이지에서 그것만 본다."""

import sqlalchemy as sa
from alembic import op

revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("grammar_item", table_kwargs={"sqlite_autoincrement": True}) as batch:
        batch.add_column(sa.Column("marked", sa.Boolean(), server_default=sa.false(), nullable=False))
        batch.add_column(sa.Column("marked_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("grammar_item", table_kwargs={"sqlite_autoincrement": True}) as batch:
        batch.drop_column("marked_at")
        batch.drop_column("marked")

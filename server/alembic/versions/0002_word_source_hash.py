"""단어에 노트 출처의 지문을 저장한다."""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("word") as batch:
        batch.add_column(sa.Column("source_hash", sa.String(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("word", recreate="never") as batch:
        batch.drop_column("source_hash")

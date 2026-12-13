"""v3 노트 넣기: 형식을 누가 정했나(판별기가 선을 넘어 서버가 정함, 사람이 고름)와 그때의 선.

표기에 한자가 없어 뺀 항목은 실행 기록의 결과(`report`의 `excluded`)에 남아 칸을 더하지 않는다.
"""

import sqlalchemy as sa
from alembic import op

revision = "0026"
down_revision = "0025"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("run", table_kwargs={"sqlite_autoincrement": True}) as batch:
        batch.add_column(sa.Column(
            "format_decided_by",
            sa.Enum("auto", "person", name="format_decided_by", native_enum=False, create_constraint=True),
            nullable=True,
        ))
        batch.add_column(sa.Column("format_threshold", sa.Float(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("run", table_kwargs={"sqlite_autoincrement": True}) as batch:
        batch.drop_constraint("format_decided_by", type_="check")
        batch.drop_column("format_threshold")
        batch.drop_column("format_decided_by")

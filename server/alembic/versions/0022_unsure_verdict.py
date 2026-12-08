"""v3 판정에 '애매'를 더한다. 판정의 CHECK 제약을 바꾼다."""

import sqlalchemy as sa
from alembic import op

revision = "0022"
down_revision = "0021"
branch_labels = None
depends_on = None

OLD = sa.Enum("맞음", "틀림", name="verdict", native_enum=False, create_constraint=True)
NEW = sa.Enum("맞음", "틀림", "애매", name="verdict", native_enum=False, create_constraint=True)


def upgrade() -> None:
    with op.batch_alter_table("judgment", table_kwargs={"sqlite_autoincrement": True}) as batch:
        batch.alter_column("verdict", existing_type=OLD, type_=NEW, existing_nullable=False)


def downgrade() -> None:
    # 예전 제약은 '애매'를 받지 않는다. 그 판정은 지운다(판정하지 않은 것으로 돌아간다)
    op.execute("DELETE FROM judgment WHERE verdict = '애매'")
    with op.batch_alter_table("judgment", table_kwargs={"sqlite_autoincrement": True}) as batch:
        batch.alter_column("verdict", existing_type=NEW, type_=OLD, existing_nullable=False)

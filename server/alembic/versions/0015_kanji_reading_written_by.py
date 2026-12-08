"""한자 읽기에 누가 적었는지(`written_by`)를 둔다. 옮겨 적음 / 에이전트 / 사전.

있던 줄은 모두 카드에서 옮겨 적은 것이다. 사전과 에이전트는 임시 한자의 음훈을 채운 것이다(35).
"""
import sqlalchemy as sa
from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def _written_by() -> sa.Enum:
    return sa.Enum("옮겨 적음", "에이전트", "사전", name="written_by", native_enum=False, create_constraint=True)


def upgrade() -> None:
    with op.batch_alter_table("kanji_reading", table_kwargs={"sqlite_autoincrement": True}) as batch:
        batch.add_column(sa.Column("written_by", _written_by(), server_default="옮겨 적음", nullable=False))


def downgrade() -> None:
    # 채운 읽기는 옮겨 적은 것과 구별할 수 없게 되므로 지운다. 내가 고친 것(`edited`)은 내 것으로 남긴다.
    op.execute("DELETE FROM kanji_reading WHERE written_by != '옮겨 적음' AND NOT edited")
    with op.batch_alter_table("kanji_reading", table_kwargs={"sqlite_autoincrement": True}) as batch:
        # 고를 수 있는 값의 검사를 먼저 떼어야 줄을 뺄 수 있다.
        batch.alter_column("written_by", existing_type=_written_by(), type_=sa.String(), existing_nullable=False)
        batch.drop_column("written_by")

"""퀴즈의 새 유형 셋(듣기, 문장 만들기, 붙는 꼴)을 기록의 유형에 더한다."""

import sqlalchemy as sa
from alembic import op

revision = "0013"
# 0011(26, 표현 입력), 0012(27, 복습 일정) 뒤에 잇는다.
down_revision = "0012"
branch_labels = None
depends_on = None

OLD = ("reading", "meaning", "surface", "category", "synonym", "antonym", "kanji", "blank", "underline")
NEW = (*OLD, "listening", "arrange", "pattern")
TABLES = ("quiz_miss", "quiz_tally")


def _type(values: tuple[str, ...]) -> sa.Enum:
    return sa.Enum(*values, name="type", native_enum=False, create_constraint=True)


def _change(old: tuple[str, ...], new: tuple[str, ...]) -> None:
    for table in TABLES:
        with op.batch_alter_table(table, recreate="always", table_kwargs={"sqlite_autoincrement": True}) as batch:
            batch.alter_column("type", existing_type=_type(old), type_=_type(new), existing_nullable=False)


def upgrade() -> None:
    _change(OLD, NEW)


def downgrade() -> None:
    for table in TABLES:
        op.execute(sa.text(f"DELETE FROM {table} WHERE type IN ('listening', 'arrange', 'pattern')"))
    _change(NEW, OLD)

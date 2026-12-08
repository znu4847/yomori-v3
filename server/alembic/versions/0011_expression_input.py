"""화면에서 표현으로 넣은 단어의 출처 "표현 입력"을 더한다."""

from contextlib import contextmanager

import sqlalchemy as sa
from alembic import op

revision = "0011"
# 26(표현 넣기)의 것이다. 같은 때의 다른 변경도 0010 뒤에 둔다. 머지할 때 관리 세션이 잇는다.
down_revision = "0010"
branch_labels = None
depends_on = None

OLD_SOURCE = ("책", "어휘 노트", "메모", "화면 입력", "추천", "표현 노트")
NEW_SOURCE = (*OLD_SOURCE, "표현 입력")
# 표를 다시 만들 때 id를 다시 쓰지 않게 한다. 처음 만든 표와 같다.
KEEP_ID = {"sqlite_autoincrement": True}


@contextmanager
def recreated(table: str):
    """표를 다시 만들어도 id의 높은 물(`sqlite_sequence`)을 지킨다. 0008과 같다."""
    connection = op.get_bind()
    seq = connection.execute(sa.text("SELECT seq FROM sqlite_sequence WHERE name = :name"), {"name": table}).scalar()
    with op.batch_alter_table(table, table_kwargs=KEEP_ID) as batch:
        yield batch
    if seq is not None:
        connection.execute(
            sa.text("UPDATE sqlite_sequence SET seq = max(seq, :seq) WHERE name = :name"), {"seq": seq, "name": table},
        )


def choice(name: str, options: tuple[str, ...]) -> sa.Enum:
    return sa.Enum(*options, name=name, native_enum=False, create_constraint=True)


def upgrade() -> None:
    with recreated("word") as batch:
        batch.alter_column("source", type_=choice("source", NEW_SOURCE), existing_type=choice("source", OLD_SOURCE),
                           existing_nullable=False)


def downgrade() -> None:
    # 예전 값에서 표현인 출처는 표현 노트뿐이다. 화면에서 넣은 표현도 표현으로 남게 그 값으로 바꾼다.
    op.execute("UPDATE word SET source = '표현 노트' WHERE source = '표현 입력'")
    with recreated("word") as batch:
        batch.alter_column("source", type_=choice("source", OLD_SOURCE), existing_type=choice("source", NEW_SOURCE),
                           existing_nullable=False)

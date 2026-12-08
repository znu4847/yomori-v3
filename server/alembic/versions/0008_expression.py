"""표현 노트. 단어에 붙는 꼴과 비슷한 것, 예문을 단어마다 여럿, 출처와 고칠 후보의 칸을 더한다."""

from contextlib import contextmanager

import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None

OLD_SOURCE = ("책", "어휘 노트", "메모", "화면 입력", "추천")
NEW_SOURCE = (*OLD_SOURCE, "표현 노트")
OLD_FIELD = ("읽기", "뜻", "표기", "줄", "그 밖")
NEW_FIELD = (*OLD_FIELD, "붙는 꼴", "예문")
# 표를 다시 만들 때 id를 다시 쓰지 않게 한다. 처음 만든 표와 같다.
KEEP_ID = {"sqlite_autoincrement": True}


@contextmanager
def recreated(table: str):
    """표를 다시 만들어도 id의 높은 물(`sqlite_sequence`)을 지킨다. 지운 단어의 id를 다시 쓰지 않게 한다."""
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
        batch.add_column(sa.Column("pattern", sa.Text(), nullable=True))
        batch.add_column(sa.Column("similar", sa.JSON(), nullable=True))
        batch.alter_column("source", type_=choice("source", NEW_SOURCE), existing_type=choice("source", OLD_SOURCE),
                           existing_nullable=False)
    with recreated("fix") as batch:
        batch.alter_column("field", type_=choice("field", NEW_FIELD), existing_type=choice("field", OLD_FIELD),
                           existing_nullable=False)
    with recreated("example") as batch:
        batch.add_column(sa.Column("note_order", sa.Integer(), nullable=True))
        batch.drop_constraint("uq_example_word_id", type_="unique")
        batch.create_index("ix_example_word_id", ["word_id"], unique=False)


def downgrade() -> None:
    # 예전 표는 단어마다 예문이 하나다. 노트의 예문을 지우고, 그래도 여럿인 단어(관리 화면에서 더 만든 것)는 첫 것만 남긴다.
    op.execute("DELETE FROM example WHERE note_order IS NOT NULL")
    op.execute("DELETE FROM example WHERE id NOT IN (SELECT min(id) FROM example GROUP BY word_id)")
    op.execute("UPDATE word SET source = '어휘 노트' WHERE source = '표현 노트'")
    # 지우는 후보 때문에만 켜져 있던 확인 필요는 끈다.
    op.execute(
        "UPDATE word SET needs_review = 0 WHERE id IN (SELECT word_id FROM fix WHERE field IN ('붙는 꼴', '예문') AND status = '대기')"
        " AND id NOT IN (SELECT word_id FROM fix WHERE field NOT IN ('붙는 꼴', '예문') AND status = '대기' AND word_id IS NOT NULL)"
    )
    op.execute("DELETE FROM fix WHERE field IN ('붙는 꼴', '예문')")
    with recreated("example") as batch:
        batch.drop_index("ix_example_word_id")
        batch.create_unique_constraint("uq_example_word_id", ["word_id"])
        batch.drop_column("note_order")
    with recreated("fix") as batch:
        batch.alter_column("field", type_=choice("field", OLD_FIELD), existing_type=choice("field", NEW_FIELD),
                           existing_nullable=False)
    with recreated("word") as batch:
        batch.alter_column("source", type_=choice("source", OLD_SOURCE), existing_type=choice("source", NEW_SOURCE),
                           existing_nullable=False)
        batch.drop_column("similar")
        batch.drop_column("pattern")

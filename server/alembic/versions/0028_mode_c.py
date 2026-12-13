"""v3 방식 C: 넣기와 작업의 방식에 C를 더한다. 방식의 CHECK 제약을 바꾼다.

C는 노트의 형식에 따라 길이 갈리는 방식이다(`yomori/routes.py`). 한자 카드는 B와 같은 `card_agent`,
어휘와 표현은 한자 에이전트(`kanji_agent`)와 단어 에이전트(`word_agent`)로 간다. 작업의 종류는 문자열이라 칸을 더하지 않는다.

내릴 때는 C의 넣기와 작업을 B로 적는다(옛 제약이 C를 받지 않는다). 그 넣기는 비교 화면에 B로 보인다.
`kanji_agent`와 `word_agent`를 모르는 옛 코드로 내리려면 그 종류의 대기 중인 작업을 먼저 끝내거나 지운다.
옛 코드는 그것을 받아 가지 못하고, 남아 있으면 다음 넣기가 시작되지 않는다.
"""

import sqlalchemy as sa
from alembic import op

revision = "0028"
down_revision = "0026"
branch_labels = None
depends_on = None

OLD = sa.Enum("v2", "A", "B", name="mode", native_enum=False, create_constraint=True)
NEW = sa.Enum("v2", "A", "B", "C", name="mode", native_enum=False, create_constraint=True)
TABLES = ("run", "task")


def upgrade() -> None:
    for table in TABLES:
        with op.batch_alter_table(table, table_kwargs={"sqlite_autoincrement": True}) as batch:
            batch.alter_column("mode", existing_type=OLD, type_=NEW, existing_nullable=False, existing_server_default="v2")


def downgrade() -> None:
    # 예전 제약은 C를 받지 않는다. C의 한자 카드는 B와 같은 길이라 B로 적는다. 어휘와 표현의 작업도 B로 남는다
    # (에이전트의 작업은 종류로 가려진다).
    for table in TABLES:
        op.execute(f"UPDATE {table} SET mode = 'B' WHERE mode = 'C'")
        with op.batch_alter_table(table, table_kwargs={"sqlite_autoincrement": True}) as batch:
            batch.alter_column("mode", existing_type=NEW, type_=OLD, existing_nullable=False, existing_server_default="v2")

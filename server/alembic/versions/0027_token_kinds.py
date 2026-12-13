"""토큰의 종류와 모델: 시도마다 쓴 토큰(`token_use`)에 입력, 출력, 캐시 읽기·쓰기, 추론 토큰과 모델, 시도의 번호를 더한다.

작업꾼이 Hermes의 사용량 파일에서 읽어 알린다. 예전 기록은 합계(`tokens`)만 있으므로 새 칸은 비워 둔다.
하루 한도는 지금처럼 `tokens`만 더한다.
"""

import sqlalchemy as sa
from alembic import op

revision = "0027"
down_revision = "0026"
branch_labels = None
depends_on = None

COLUMNS = ("attempt", "input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens", "reasoning_tokens")


def upgrade() -> None:
    with op.batch_alter_table("token_use", table_kwargs={"sqlite_autoincrement": True}) as batch:
        batch.add_column(sa.Column("model", sa.String(), nullable=True))
        for name in COLUMNS:
            batch.add_column(sa.Column(name, sa.Integer(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("token_use", table_kwargs={"sqlite_autoincrement": True}) as batch:
        for name in reversed(COLUMNS):
            batch.drop_column(name)
        batch.drop_column("model")

"""v3 단어장에 없는 비슷한 말·반대말(명세 "화면/v3 단어 상세"): `word_outside`를 만든다. 0028(방식 C) 뒤에 잇는다.

관련어를 찾는 에이전트가 후보 밖에서 떠올린 단어(`others`)를 이제 버리지 않고 그 단어에 남긴다. 올릴 때 이미 끝난
`relate` 작업의 출력에 남은 `others`를 이 표로 옮긴다(백필). 단어장에 같은 표기와 읽기의 단어가 있는 것은 그때 이미
관련어로 이었으므로 옮기지 않는다. 내릴 때는 표를 지운다.
"""

import json
from datetime import datetime, timezone

import sqlalchemy as sa
from alembic import op

revision = "0029"
down_revision = "0028"
branch_labels = None
depends_on = None

KIND = sa.Enum("동의", "유의", "반의", name="kind", native_enum=False, create_constraint=True)
SOURCE = sa.Enum("에이전트", "사전", name="source", native_enum=False, create_constraint=True)
# relate의 others는 단어마다 셋까지 받았다(`yomori/agent/relate.py`의 OTHERS_LIMIT)
OTHERS_LIMIT = 3


def hiragana(text: str) -> str:
    """가타카나를 히라가나로(`yomori.importer.readings.hiragana`와 같은 규칙). 마이그레이션은 앱 코드에 기대지 않는다."""
    return "".join(chr(ord(char) - 0x60) if "ァ" <= char <= "ヶ" else char for char in text)


def loads(value):
    if value is None or isinstance(value, (dict, list)):
        return value
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return None


def backfill(connection) -> None:
    words = {(surface, hiragana(reading or "")) for surface, reading in connection.execute(
        sa.text("SELECT surface, reading FROM word"))}
    alive = {row[0] for row in connection.execute(sa.text("SELECT id FROM word"))}
    kept: set[tuple[int, str, str]] = set()
    now = datetime.now(timezone.utc).replace(tzinfo=None).isoformat(" ")
    rows = connection.execute(sa.text(
        "SELECT id, run_id, target, output, finished_at FROM task "
        "WHERE kind = 'relate' AND status = '끝남' AND output IS NOT NULL ORDER BY id"
    )).all()
    for _, run_id, target, output, finished_at in rows:
        ids = (loads(target) or {}).get("word", [])
        answers = (loads(output) or {}).get("words", [])
        for answer in answers if isinstance(answers, list) else []:
            ref = answer.get("ref") if isinstance(answer, dict) else None
            if not isinstance(ref, int) or not 1 <= ref <= len(ids) or ids[ref - 1] not in alive:
                continue
            word_id = ids[ref - 1]
            for other in (answer.get("others") or [])[:OTHERS_LIMIT]:
                if not isinstance(other, dict):
                    continue
                surface = str(other.get("surface") or "").strip()
                reading = hiragana(str(other.get("reading") or "").strip())
                kind = other.get("kind")
                if not surface or not reading or kind not in ("동의", "유의", "반의"):
                    continue
                if (surface, reading) in words or (word_id, surface, reading) in kept:
                    continue
                kept.add((word_id, surface, reading))
                connection.execute(sa.text(
                    "INSERT INTO word_outside (word_id, surface, reading, kind, source, run_id, created_at) "
                    "VALUES (:word, :surface, :reading, :kind, '에이전트', :run, :at)"
                ), {"word": word_id, "surface": surface, "reading": reading, "kind": kind, "run": run_id,
                    "at": finished_at or now})


def upgrade() -> None:
    op.create_table(
        "word_outside",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("word_id", sa.Integer(), sa.ForeignKey("word.id", ondelete="CASCADE"), nullable=False),
        sa.Column("surface", sa.Text(), nullable=False),
        sa.Column("reading", sa.Text(), nullable=False),
        sa.Column("kind", KIND, nullable=False),
        sa.Column("source", SOURCE, nullable=False),
        sa.Column("run_id", sa.Integer(), sa.ForeignKey("run.id", ondelete="SET NULL"), nullable=True),
        sa.Column("import_run_id", sa.Integer(), sa.ForeignKey("run.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("word_id", "surface", "reading"),
        sqlite_autoincrement=True,
    )
    op.create_index("ix_word_outside_word_id", "word_outside", ["word_id"])
    backfill(op.get_bind())


def downgrade() -> None:
    op.drop_index("ix_word_outside_word_id", table_name="word_outside")
    op.drop_table("word_outside")

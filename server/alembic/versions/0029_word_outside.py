"""v3 단어장에 없는 비슷한 말·반대말(명세 "화면/v3 단어 상세"): `word_outside`를 만든다. 0028(방식 C) 뒤에 잇는다.

관련어를 찾는 에이전트가 후보 밖에서 떠올린 단어(`others`)를 이제 버리지 않고 그 단어에 남긴다. 올릴 때 이미 끝난
`relate` 작업의 출력에 남은 `others`를 다시 읽는다(백필). 지금 단어장에 같은 표기와 읽기의 단어가 없으면 이 표에 남기고,
그 작업이 끝난 뒤에 단어장에 들어왔으면 관련어로 잇는다(그때는 단어장에 없어 버려졌던 단어다. 그때 이미 있던 단어는
그때 이어졌으니 지금 짝이 없으면 학습자가 지운 것이라 다시 잇지 않는다). 그 줄의 후보였던 단어는 에이전트가 relations에서
판단했으므로 잇지 않고, 이미 이어진 짝은 고치지 않는다(앱의 `apply_relate`와 같다). 내릴 때는 표를 지운다. 이은 관련어는 둔다.
"""

import json
from datetime import datetime, timezone

import sqlalchemy as sa
from alembic import op

revision = "0029"
down_revision = "0028"
branch_labels = None
depends_on = None

KIND = sa.Enum("동의", "유의", "반의", "참조", name="kind", native_enum=False, create_constraint=True)
SOURCE = sa.Enum("에이전트", "사전", name="source", native_enum=False, create_constraint=True)
# relate의 others는 단어마다 셋까지 받았다(`yomori/agent/relate.py`의 OTHERS_LIMIT)
OTHERS_LIMIT = 3


# 가타카나를 히라가나로(`yomori.importer.readings`의 KATAKANA와 같은 표). 마이그레이션은 앱 코드에 기대지 않는다
KATAKANA = {n: chr(n - 0x60) for start, end in ((0x30A1, 0x30F6), (0x30FD, 0x30FE)) for n in range(start, end + 1)}
KATAKANA.update(str.maketrans({"ヷ": "わ゙", "ヸ": "ゐ゙", "ヹ": "ゑ゙", "ヺ": "を゙", "ヿ": "こと"}))


def hiragana(text: str) -> str:
    return text.translate(KATAKANA)


def kana_only(text: str) -> bool:
    """`yomori.importer.readings.kana_only`와 같다."""
    return bool(text) and all(
        "\u3041" <= char <= "\u309f" or ("\u30a1" <= char <= "\u30ff" and char != "・") for char in text
    )


def plain(surface: str) -> bool:
    """`yomori.outside.plain`과 같다."""
    return bool(surface) and not surface.startswith(".") and not any(
        char.isspace() or char in "/\\" for char in surface
    )


def loads(value):
    if value is None or isinstance(value, (dict, list)):
        return value
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return None


def backfill(connection) -> None:
    words: dict[tuple[str, str], int] = {}
    created: dict[int, str] = {}
    for word_id, surface, reading, created_at in connection.execute(
        sa.text("SELECT id, surface, reading, created_at FROM word ORDER BY id")
    ):
        words[surface, hiragana(reading or "")] = word_id  # 같은 표기·읽기가 여럿이면 나중에 들어온 것
        created[word_id] = str(created_at or "")
    alive = set(words.values()) | {row[0] for row in connection.execute(sa.text("SELECT id FROM word"))}
    pairs = {tuple(row) for row in connection.execute(sa.text("SELECT word_a_id, word_b_id FROM word_relation"))}
    kept: set[tuple[int, str, str]] = set()
    now = datetime.now(timezone.utc).replace(tzinfo=None).isoformat(" ")
    rows = connection.execute(sa.text(
        "SELECT id, run_id, target, input, output, finished_at FROM task "
        "WHERE kind = 'relate' AND status = '끝남' AND output IS NOT NULL ORDER BY id"
    )).all()
    for _, run_id, target, given, output, finished_at in rows:
        ids = (loads(target) or {}).get("word", [])
        inputs = (loads(given) or {}).get("words", [])
        answers = (loads(output) or {}).get("words", [])
        at = finished_at or now
        for answer in answers if isinstance(answers, list) else []:
            ref = answer.get("ref") if isinstance(answer, dict) else None
            if not isinstance(ref, int) or not 1 <= ref <= len(ids) or ids[ref - 1] not in alive:
                continue
            word_id = ids[ref - 1]
            row = inputs[ref - 1] if isinstance(inputs, list) and ref <= len(inputs) and isinstance(inputs[ref - 1], dict) else {}
            candidates = {item.get("id") for item in row.get("candidates") or [] if isinstance(item, dict)}
            for other in (answer.get("others") or [])[:OTHERS_LIMIT]:
                if not isinstance(other, dict):
                    continue
                surface = str(other.get("surface") or "").strip()
                reading = hiragana("".join(str(other.get("reading") or "").split()))
                kind = other.get("kind")
                if not surface or not reading or kind not in ("동의", "유의", "반의"):
                    continue
                other_id = words.get((surface, reading))
                if other_id is not None:
                    pair = tuple(sorted((word_id, other_id)))
                    # 그 작업이 끝난 뒤에 들어온 단어만 잇는다. 그때 이미 있던 단어는 그때 이어졌고, 지금 짝이 없으면
                    # 학습자가 지운 것이다
                    late = finished_at is not None and created[other_id] > str(finished_at)
                    if other_id == word_id or other_id in candidates or pair in pairs or not late:
                        continue
                    pairs.add(pair)
                    connection.execute(sa.text(
                        "INSERT INTO word_relation (word_a_id, word_b_id, kind, note, created_by, edited, created_at, "
                        "updated_at) VALUES (:a, :b, :kind, NULL, '에이전트', 0, :at, :at)"
                    ), {"a": pair[0], "b": pair[1], "kind": kind, "at": at})
                    continue
                # 단어장에 없고 넣을 수도 없는 줄(읽기가 가나가 아니다, 표기가 plain이 아니다)은 남기지 않는다(앱의 `outside.keep`과 같다)
                if not plain(surface) or not kana_only(reading) or (word_id, surface, reading) in kept:
                    continue
                kept.add((word_id, surface, reading))
                connection.execute(sa.text(
                    "INSERT INTO word_outside (word_id, surface, reading, kind, source, run_id, created_at) "
                    "VALUES (:word, :surface, :reading, :kind, '에이전트', :run, :at)"
                ), {"word": word_id, "surface": surface, "reading": reading, "kind": kind, "run": run_id, "at": at})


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

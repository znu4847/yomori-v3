"""고칠 후보의 표를 만들고, 확인이 필요한 이유(`review_note`)에 글로 적혀 있던 것을 후보로 옮긴다."""

import re
from datetime import datetime, timezone

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

FIELDS = ("읽기", "뜻", "표기", "줄", "그 밖")
CODE = (
    re.compile(r"카드의 한자\(.\)가 표기에 없다"),
    re.compile(r"같은 (카드|어휘 노트)\(.+\)에 두 번 적혀 있다"),
)
# 에이전트의 이유 안에도 ` / `가 있을 수 있다. 아는 머리말로 시작하는 조각에서만 나눈다.
HEAD = re.compile(
    r"(읽기|뜻|표기): |사전의 읽기: |카드의 한자\(.\)가 표기에 없다$|같은 (카드|어휘 노트)\(.+\)에 두 번 적혀 있다$"
    r"|뜻이 없다$|제목에 뜻이 없다$|읽기 종류를 에이전트가 확신하지 못했다$|뜻을 에이전트가 확신하지 못했다$"
    r"|뜻이 카드마다 다르다: |사전에 없어 웹에서 확인함"
)


def split_note(note: str) -> list[str]:
    parts: list[str] = []
    for piece in note.split(" / "):
        if parts and not HEAD.match(piece):
            parts[-1] += " / " + piece
        else:
            parts.append(piece)
    return [part for part in parts if part.strip()]


def read_part(part: str, kanji: bool) -> tuple[str, str, str | None, str, bool]:
    """조각 하나를 (칸, 이유, 제안, 찾은 쪽, 꼴을 알아보았는가)로 읽는다."""
    if part.startswith("사전의 읽기: "):
        readings = part.removeprefix("사전의 읽기: ").split(", ")
        return "읽기", part, readings[0] if len(readings) == 1 else None, "코드", True
    if part in ("뜻이 없다", "제목에 뜻이 없다"):
        return "뜻", part, None, "코드", True
    if any(pattern.fullmatch(part) for pattern in CODE):
        return "그 밖", part, None, "코드", True
    if part.startswith("뜻이 카드마다 다르다: ") or part == "뜻을 에이전트가 확신하지 못했다":
        return "뜻", part, None, "에이전트", True
    if part == "읽기 종류를 에이전트가 확신하지 못했다" or part.startswith("사전에 없어 웹에서 확인함"):
        return "그 밖", part, None, "에이전트", True
    match = re.match(r"(읽기|뜻|표기): ", part)
    if match and not kanji:
        body = part[match.end():]
        suggestion = None
        mark = body.rfind(" (제안: ")
        if mark != -1 and body.endswith(")"):
            body, suggestion = body[:mark], body[mark + len(" (제안: "):-1]
        return match[1], body, suggestion, "에이전트", True
    return "그 밖", part, None, "에이전트", False


def upgrade() -> None:
    fix = op.create_table(
        "fix",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("kanji_id", sa.Integer(), nullable=True),
        sa.Column("word_id", sa.Integer(), nullable=True),
        sa.Column("field", sa.Enum(*FIELDS, name="field", native_enum=False, create_constraint=True), nullable=False),
        sa.Column("current", sa.Text(), nullable=True),
        sa.Column("suggestion", sa.Text(), nullable=True),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("note", sa.Text(), nullable=False),
        sa.Column(
            "found_by", sa.Enum("코드", "에이전트", name="found_by", native_enum=False, create_constraint=True),
            nullable=False,
        ),
        sa.Column(
            "status", sa.Enum("대기", "고침", "맞음", name="status", native_enum=False, create_constraint=True),
            server_default="대기", nullable=False,
        ),
        sa.Column("fixed", sa.Text(), nullable=True),
        sa.Column(
            "note_status",
            sa.Enum("대기", "적용함", "적용 못 함", "해당 없음", name="note_status", native_enum=False, create_constraint=True),
            nullable=True,
        ),
        sa.Column("note_lines", sa.JSON(none_as_null=True), nullable=True),
        sa.Column("note_reason", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("applied_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("(kanji_id IS NULL) != (word_id IS NULL)", name=op.f("ck_fix_one_target")),
        sa.ForeignKeyConstraint(["kanji_id"], ["kanji.id"], name=op.f("fk_fix_kanji_id_kanji"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["word_id"], ["word.id"], name=op.f("fk_fix_word_id_word"), ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_fix")),
        sqlite_autoincrement=True,
    )
    op.create_index(op.f("ix_fix_kanji_id"), "fix", ["kanji_id"])
    op.create_index(op.f("ix_fix_word_id"), "fix", ["word_id"])
    op.create_index(op.f("ix_fix_status"), "fix", ["status"])

    # 지금까지 글로 적어 둔 이유를 후보로 옮긴다. `review_note`는 그대로 둔다.
    # 확인 필요가 꺼진 줄의 글은 이미 맞다고 한 것이므로 "맞음"으로 옮긴다. 같은 값을 다시 의심하지 않게 된다.
    connection = op.get_bind()
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    glosses: dict[int, list[str]] = {}
    for word_id, gloss in connection.execute(sa.text(
        "SELECT word_id, gloss FROM word_gloss ORDER BY word_id, position, id"
    )):
        glosses.setdefault(word_id, []).append(gloss)

    rows = []
    unread = 0
    for word_id, surface, reading, needs_review, note in connection.execute(sa.text(
        "SELECT id, surface, reading, needs_review, review_note FROM word "
        "WHERE review_note IS NOT NULL AND review_note != '' ORDER BY id"
    )).all():
        values = {"읽기": reading, "표기": surface, "뜻": ", ".join(glosses.get(word_id, []))}
        for part in split_note(note):
            field, reason, suggestion, found_by, known = read_part(part, kanji=False)
            unread += not known
            rows.append({
                "word_id": word_id, "kanji_id": None, "field": field, "current": values.get(field),
                "suggestion": suggestion, "reason": reason, "note": part, "found_by": found_by,
                "status": "대기" if needs_review else "맞음", "created_at": now,
                "decided_at": None if needs_review else now,
            })
    for kanji_id, meaning, needs_review, note in connection.execute(sa.text(
        "SELECT id, meaning, needs_review, review_note FROM kanji "
        "WHERE review_note IS NOT NULL AND review_note != '' ORDER BY id"
    )).all():
        for part in split_note(note):
            field, reason, suggestion, found_by, known = read_part(part, kanji=True)
            unread += not known
            rows.append({
                "word_id": None, "kanji_id": kanji_id, "field": field,
                "current": (meaning or "") if field == "뜻" else None,
                "suggestion": suggestion, "reason": reason, "note": part, "found_by": found_by,
                "status": "대기" if needs_review else "맞음", "created_at": now,
                "decided_at": None if needs_review else now,
            })
    if rows:
        op.bulk_insert(fix, rows)
    # 확인 필요가 켜져 있는데 이유가 비어 있던 줄은 후보가 없어 띠에 줄이 없다. 화면이 이유 없는 띠로 보여 준다.
    if rows:
        print(f"0004: 확인이 필요한 이유 {len(rows)}개를 후보로 옮겼다. 꼴을 알아보지 못해 '그 밖'으로 둔 것 {unread}개")


def downgrade() -> None:
    op.drop_index(op.f("ix_fix_status"), table_name="fix")
    op.drop_index(op.f("ix_fix_word_id"), table_name="fix")
    op.drop_index(op.f("ix_fix_kanji_id"), table_name="fix")
    op.drop_table("fix")

import re
from datetime import date, datetime
from typing import Any

from sqlalchemy import (
    JSON, Boolean, CheckConstraint, Date, Enum, Float, ForeignKey, Integer, String, Text,
    UniqueConstraint, event, false, inspect, text,
)
from sqlalchemy.orm import Mapped, Session, mapped_column, relationship

from yomori import values
from yomori.db import Base, UTCDateTime, utc_now


def choice(name: str, options: tuple[str, ...]) -> Enum:
    return Enum(*options, name=name, native_enum=False, create_constraint=True)


class EditedFields:
    edited: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, onupdate=utc_now)


class ReviewFields:
    needs_review: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    review_note: Mapped[str | None] = mapped_column(Text)


class Kanji(EditedFields, ReviewFields, Base):
    __tablename__ = "kanji"
    __table_args__ = (CheckConstraint("length(char) = 1", name="char_length"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    char: Mapped[str] = mapped_column(String, unique=True)
    book_id: Mapped[str | None]
    meaning: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(choice("status", values.KANJI_STATUS))
    source_hash: Mapped[str | None]

    def __str__(self) -> str:
        return self.char


class KanjiReading(EditedFields, Base):
    __tablename__ = "kanji_reading"
    __table_args__ = (
        UniqueConstraint("kanji_id", "kind", "reading", "surface"),
        CheckConstraint("kind != '음' OR surface = ''", name="on_reading_surface"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    kanji_id: Mapped[int] = mapped_column(ForeignKey("kanji.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(choice("kind", values.KANJI_READING_KIND))
    reading: Mapped[str]
    surface: Mapped[str] = mapped_column(default="", server_default=text("''"))
    written_by: Mapped[str] = mapped_column(
        choice("written_by", values.KANJI_READING_WRITTEN_BY), default="옮겨 적음", server_default="옮겨 적음",
    )

    kanji: Mapped[Kanji] = relationship()

    def __str__(self) -> str:
        return f"{self.surface or self.kanji} {self.reading}"


class Memo(EditedFields, Base):
    __tablename__ = "memo"

    id: Mapped[int] = mapped_column(primary_key=True)
    slug: Mapped[str] = mapped_column(unique=True)
    original: Mapped[str] = mapped_column(Text)
    source_hash: Mapped[str | None]
    kind: Mapped[str | None] = mapped_column(choice("kind", values.MEMO_KIND))
    body: Mapped[str | None] = mapped_column(Text)
    additions: Mapped[list[str] | None] = mapped_column(JSON(none_as_null=True))

    def __str__(self) -> str:
        return self.slug


class Word(EditedFields, ReviewFields, Base):
    __tablename__ = "word"
    __table_args__ = (UniqueConstraint("surface", "reading"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    surface: Mapped[str]
    reading: Mapped[str]
    source: Mapped[str] = mapped_column(choice("source", values.WORD_SOURCE))
    source_memo_id: Mapped[int | None] = mapped_column(ForeignKey("memo.id", ondelete="SET NULL"))
    pos: Mapped[str | None] = mapped_column(Text)
    agent_done: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    source_hash: Mapped[str | None]
    # 표현의 붙는 꼴. 빈자리에 무엇이 어떤 꼴로 붙는가를 적은 글이다(동사 ない형 (する → せざる)).
    pattern: Mapped[str | None] = mapped_column(Text)
    # 표현 노트의 "비슷한 것"에 적힌 표기. 단어장에 있는 것은 유의 관계로도 잇는다.
    similar: Mapped[list[str] | None] = mapped_column(JSON(none_as_null=True))

    source_memo: Mapped[Memo | None] = relationship()

    def __str__(self) -> str:
        return f"{self.surface} {self.reading}"


class WordGloss(EditedFields, Base):
    __tablename__ = "word_gloss"
    __table_args__ = (UniqueConstraint("word_id", "gloss_key"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    word_id: Mapped[int] = mapped_column(ForeignKey("word.id", ondelete="CASCADE"))
    position: Mapped[int]
    gloss: Mapped[str] = mapped_column(Text)
    gloss_key: Mapped[str] = mapped_column(Text)
    written_by: Mapped[str] = mapped_column(choice("written_by", values.GLOSS_WRITTEN_BY))

    word: Mapped[Word] = relationship()

    def __str__(self) -> str:
        return self.gloss


class Example(EditedFields, Base):
    """단어의 예문. 단어마다 셋까지이고(29), 표현 노트의 것은 적힌 만큼이다. 명세 "데이터 모델"의 "예문"."""
    __tablename__ = "example"

    id: Mapped[int] = mapped_column(primary_key=True)
    word_id: Mapped[int] = mapped_column(ForeignKey("word.id", ondelete="CASCADE"), index=True)
    # 표현 노트에 적힌 순서(1부터). 노트에서 읽은 예문에만 있다.
    note_order: Mapped[int | None]
    sentence: Mapped[str] = mapped_column(Text)
    reading: Mapped[str] = mapped_column(Text)
    korean: Mapped[str] = mapped_column(Text)
    # 문장에서 그 단어가 차지하는 글자. 활용했으면 활용한 꼴이다.
    form: Mapped[str] = mapped_column(Text)
    written_by: Mapped[str] = mapped_column(choice("written_by", values.EXAMPLE_WRITTEN_BY))
    unsure: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    # 예문을 쓸 때의 단어(표기, 읽기, 뜻)의 지문. 지금의 것과 다르면 다시 쓴다.
    source_hash: Mapped[str | None]

    word: Mapped[Word] = relationship()

    def __str__(self) -> str:
        return self.sentence


class Category(EditedFields, Base):
    __tablename__ = "category"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(unique=True)

    def __str__(self) -> str:
        return self.name


class WordKanji(EditedFields, Base):
    __tablename__ = "word_kanji"
    __table_args__ = (
        UniqueConstraint("word_id", "position"),
        CheckConstraint("position >= 1", name="positive_position"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    word_id: Mapped[int] = mapped_column(ForeignKey("word.id", ondelete="CASCADE"))
    kanji_id: Mapped[int] = mapped_column(ForeignKey("kanji.id", ondelete="CASCADE"))
    position: Mapped[int]
    reading_type: Mapped[str] = mapped_column(
        choice("reading_type", values.WORD_KANJI_READING_TYPE), default="모름", server_default="모름",
    )
    card_order: Mapped[int | None]

    word: Mapped[Word] = relationship()
    kanji: Mapped[Kanji] = relationship()

    def __str__(self) -> str:
        return f"{self.word} · {self.kanji} ({self.position})"


class WordCategory(EditedFields, Base):
    __tablename__ = "word_category"
    __table_args__ = (UniqueConstraint("word_id", "category_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    word_id: Mapped[int] = mapped_column(ForeignKey("word.id", ondelete="CASCADE"))
    category_id: Mapped[int] = mapped_column(ForeignKey("category.id", ondelete="CASCADE"))
    assigned_by: Mapped[str] = mapped_column(choice("assigned_by", values.CATEGORY_ASSIGNED_BY))

    word: Mapped[Word] = relationship()
    category: Mapped[Category] = relationship()

    def __str__(self) -> str:
        return f"{self.word} · {self.category}"


class MemoLink(EditedFields, Base):
    __tablename__ = "memo_link"
    __table_args__ = (
        CheckConstraint("(kanji_id IS NULL) != (word_id IS NULL)", name="one_target"),
        UniqueConstraint("memo_id", "kanji_id", "linked_by"),
        UniqueConstraint("memo_id", "word_id", "linked_by"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    memo_id: Mapped[int] = mapped_column(ForeignKey("memo.id", ondelete="CASCADE"))
    kanji_id: Mapped[int | None] = mapped_column(ForeignKey("kanji.id", ondelete="CASCADE"))
    word_id: Mapped[int | None] = mapped_column(ForeignKey("word.id", ondelete="CASCADE"))
    linked_by: Mapped[str] = mapped_column(choice("linked_by", values.MEMO_LINKED_BY))

    memo: Mapped[Memo] = relationship()
    kanji: Mapped[Kanji | None] = relationship()
    word: Mapped[Word | None] = relationship()

    def __str__(self) -> str:
        return f"{self.memo} · {self.kanji or self.word}"


class WordRelation(EditedFields, Base):
    __tablename__ = "word_relation"
    __table_args__ = (
        CheckConstraint("word_a_id < word_b_id", name="ordered_words"),
        UniqueConstraint("word_a_id", "word_b_id", "kind"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    word_a_id: Mapped[int] = mapped_column(ForeignKey("word.id", ondelete="CASCADE"))
    word_b_id: Mapped[int] = mapped_column(ForeignKey("word.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(choice("kind", values.WORD_RELATION_KIND))
    note: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[str] = mapped_column(choice("created_by", values.RELATION_CREATED_BY))

    word_a: Mapped[Word] = relationship(foreign_keys=[word_a_id])
    word_b: Mapped[Word] = relationship(foreign_keys=[word_b_id])

    def __str__(self) -> str:
        return f"{self.word_a} · {self.word_b} ({self.kind})"


class WordOutside(Base):
    """단어장에 없는 비슷한 말·반대말(명세 "화면/v3 단어 상세"). 관련어를 찾을 때 떠올랐지만 단어장에 없어 잇지 못한 단어다.
    같은 표기와 읽기의 단어가 단어장에 들어오면 관련어로 잇고 이 줄은 지운다(`yomori.outside.settle`)."""
    __tablename__ = "word_outside"
    __table_args__ = (UniqueConstraint("word_id", "surface", "reading"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    word_id: Mapped[int] = mapped_column(ForeignKey("word.id", ondelete="CASCADE"), index=True)
    surface: Mapped[str] = mapped_column(Text)
    reading: Mapped[str] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(choice("kind", values.WORD_RELATION_KIND))
    source: Mapped[str] = mapped_column(choice("source", values.OUTSIDE_SOURCE))
    # 이 줄을 남긴 넣기. 그 넣기를 지워도 줄은 남는다
    run_id: Mapped[int | None] = mapped_column(ForeignKey("run.id", ondelete="SET NULL"))
    # "단어장에 넣기"로 시작한 넣기. 그 넣기가 줄에 서 있거나 도는 동안 화면은 "넣는 중"이다
    import_run_id: Mapped[int | None] = mapped_column(ForeignKey("run.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)

    word: Mapped[Word] = relationship(foreign_keys=[word_id])


class Run(Base):
    __tablename__ = "run"

    id: Mapped[int] = mapped_column(primary_key=True)
    # v3 노트 넣기: 줄에 서서 아직 시작하지 않은 넣기는 비어 있다
    started_at: Mapped[datetime | None] = mapped_column(UTCDateTime, default=utc_now)
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    created: Mapped[int] = mapped_column(default=0, server_default=text("0"))
    updated: Mapped[int] = mapped_column(default=0, server_default=text("0"))
    skipped: Mapped[int] = mapped_column(default=0, server_default=text("0"))
    tokens: Mapped[int] = mapped_column(default=0, server_default=text("0"))
    report: Mapped[Any | None] = mapped_column(JSON(none_as_null=True), nullable=True)
    # v3: 이 넣기가 올린 작업을 어느 방식으로 돌리는가
    mode: Mapped[str] = mapped_column(choice("mode", values.AGENT_MODES), default="v2", server_default="v2")
    # v3 실험실: 이 넣기의 작업을 모두 이 Hermes 모델과 공급자로 부른다. 비어 있으면 작업꾼의 기본값이다
    model: Mapped[str | None]
    provider: Mapped[str | None]
    # v3 실험실: 넣을 때 적은 한 줄
    memo: Mapped[str | None] = mapped_column(Text)
    # v3 노트 넣기: 어디서 왔나. 노트 폴더(Mac의 명령, 실험실)의 넣기는 "folder"다
    source: Mapped[str] = mapped_column(choice("source", values.RUN_SOURCE), default="folder", server_default="folder")
    # 화면에서 넣은 노트: 보일 이름(올린 파일의 이름이나 "붙여넣은 글"), 형식, 글, 읽은 단어 수, 판별기의 확률
    note: Mapped[str | None]
    format: Mapped[str | None] = mapped_column(choice("format", values.NOTE_FORMAT))
    note_text: Mapped[str | None] = mapped_column(Text)
    note_words: Mapped[int | None]
    probabilities: Mapped[Any | None] = mapped_column(JSON(none_as_null=True), nullable=True)
    # 형식을 누가 정했나. 판별기의 확률이 선을 넘어 서버가 정했으면 "auto", 사람이 골랐으면 "person"이다.
    # 노트 폴더의 넣기와 이 칸을 두기 전의 넣기는 비어 있다
    format_decided_by: Mapped[str | None] = mapped_column(choice("format_decided_by", values.FORMAT_DECIDED_BY))
    # 형식을 정할 때의 선(YOMORI_FORMAT_THRESHOLD). 뒤에 선을 바꿔도 그때의 판단을 보인다. 선이 없었으면 비어 있다
    format_threshold: Mapped[float | None] = mapped_column(Float)
    # 줄: 상태와 줄에 선 때. 노트 폴더의 넣기는 줄을 거치지 않아 둘 다 비어 있다
    queue: Mapped[str | None] = mapped_column(choice("queue", values.RUN_QUEUE))
    queued_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    # 줄의 넣기가 노트를 두기 전, 그 자리(노트 폴더에서 본 이름)마다의 글. 없던 자리는 null이다.
    # 넣다가 실패하거나 서버가 멈추면 이것으로 되돌린다. 넣기를 마치면 비운다
    note_before: Mapped[Any | None] = mapped_column(JSON(none_as_null=True), nullable=True)

    def __str__(self) -> str:
        return f"실행 {self.id} ({self.started_at or '대기'})"


class Intake(Base):
    __tablename__ = "intake"

    id: Mapped[int] = mapped_column(primary_key=True)
    surface: Mapped[str]
    reading: Mapped[str | None]
    categories: Mapped[list[int]] = mapped_column(
        JSON(none_as_null=True), default=list, server_default="[]",
    )
    in_dict: Mapped[bool] = mapped_column(Boolean, server_default=false())
    step: Mapped[str | None] = mapped_column(choice("step", values.INTAKE_STEP))
    status: Mapped[str] = mapped_column(choice("status", values.INTAKE_STATUS))
    reason: Mapped[str | None] = mapped_column(Text)
    word_id: Mapped[int | None] = mapped_column(ForeignKey("word.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)

    word: Mapped[Word | None] = relationship()

    def __str__(self) -> str:
        return f"{self.surface} ({self.status})"


class Task(Base):
    __tablename__ = "task"

    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str]
    target: Mapped[dict[str, list[str] | list[int]] | None] = mapped_column(JSON(none_as_null=True))
    input: Mapped[Any] = mapped_column(JSON(none_as_null=True), nullable=False)
    output: Mapped[Any | None] = mapped_column(JSON(none_as_null=True), nullable=True)
    status: Mapped[str] = mapped_column(
        choice("status", values.TASK_STATUS), default="대기", server_default="대기",
    )
    origin: Mapped[str] = mapped_column(choice("origin", values.TASK_ORIGIN))
    run_id: Mapped[int | None] = mapped_column(ForeignKey("run.id", ondelete="SET NULL"))
    intake_id: Mapped[int | None] = mapped_column(ForeignKey("intake.id", ondelete="SET NULL"))
    attempts: Mapped[int] = mapped_column(default=0, server_default=text("0"))
    tokens: Mapped[int] = mapped_column(default=0, server_default=text("0"))
    reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)
    claimed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    # v3: 어느 방식으로 도는가. 넣기의 작업은 그 넣기의 방식을 따른다(아래 before_flush)
    mode: Mapped[str] = mapped_column(choice("mode", values.AGENT_MODES), default="v2", server_default="v2")
    # v3: 지시문의 판("v2", "A-1", "B-1"). 작업꾼이 부를 때 적는다
    prompt_version: Mapped[str | None]
    # v3 실험실: 마지막 시도에 실제로 부른 모델. 작업꾼이 결과나 실패와 함께 알린다
    model: Mapped[str | None]

    run: Mapped[Run | None] = relationship()
    intake: Mapped[Intake | None] = relationship()

    def __str__(self) -> str:
        return f"{self.kind} #{self.id} ({self.status})"


class ToolCall(Base):
    """v3: 에이전트가 MCP 도구를 부른 한 번. 어느 작업에서 불렀는지와 결과를 남긴다."""
    __tablename__ = "tool_call"

    id: Mapped[int] = mapped_column(primary_key=True)
    task_id: Mapped[int] = mapped_column(ForeignKey("task.id", ondelete="CASCADE"), index=True)
    tool: Mapped[str]
    arguments: Mapped[Any] = mapped_column(JSON(none_as_null=True), nullable=False)
    ok: Mapped[bool] = mapped_column(Boolean)
    message: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)
    # 에이전트 흐름: 몇 번째 시도에서 불렀는가(작업의 attempts + 1), 도구가 돌려준 result(거절이면 null),
    # 이 호출로 이은 Hermes의 호출 id(`agent_event.call_id`). 시도가 닫힐 때 서버의 기록만으로 붙였으면 `server-<id>`이고,
    # 그 뒤에 늦게 온 Hermes의 호출과 맞으면 그 호출의 id로 바뀐다(흐름의 줄은 `server-<id>` 그대로). 흐름이 생기기 전의
    # 줄은 셋 다 비어 있다.
    attempt: Mapped[int | None]
    result: Mapped[Any | None] = mapped_column(JSON(none_as_null=True), nullable=True)
    call_id: Mapped[str | None]

    def __str__(self) -> str:
        return f"{self.tool} #{self.id}"


class TaskAttempt(Base):
    """에이전트 흐름: 작업꾼이 작업을 받아 간 한 번. 받아 갈 때 열고, 결과나 실패, 되돌림으로 닫는다."""
    __tablename__ = "task_attempt"
    __table_args__ = (UniqueConstraint("task_id", "number"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    task_id: Mapped[int] = mapped_column(ForeignKey("task.id", ondelete="CASCADE"), index=True)
    number: Mapped[int]
    started_at: Mapped[datetime] = mapped_column(UTCDateTime)
    ended_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    # 닫힌 까닭: 작업의 상태(끝남, 실패)이거나 다시 큐로 돌린 것(대기)
    outcome: Mapped[str | None]
    # 작업꾼이 이 시도의 기록을 마지막으로 올린 때. 응답 대기를 가르는 데 쓴다
    seen_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    # 이 시도가 쓴 토큰. 작업꾼이 알린 실제 값만 적는다(어림이거나 알리지 못했으면 비어 있다)
    tokens: Mapped[int | None]


class AgentEvent(Base):
    """에이전트 흐름의 한 줄. 작업 안에서 `seq`가 1부터 늘고 바뀌지 않는다. 같은 `key`는 한 번만 남는다."""
    __tablename__ = "agent_event"
    __table_args__ = (UniqueConstraint("task_id", "seq"), UniqueConstraint("task_id", "key"))

    id: Mapped[int] = mapped_column(primary_key=True)
    task_id: Mapped[int] = mapped_column(ForeignKey("task.id", ondelete="CASCADE"), index=True)
    attempt: Mapped[int]
    seq: Mapped[int]
    key: Mapped[str]
    type: Mapped[str] = mapped_column(choice("type", values.AGENT_EVENT_TYPE))
    at: Mapped[datetime] = mapped_column(UTCDateTime)
    tokens: Mapped[int | None]
    text: Mapped[str | None] = mapped_column(Text)
    call_id: Mapped[str | None]
    tool: Mapped[str | None]
    arguments: Mapped[Any | None] = mapped_column(JSON(none_as_null=True), nullable=True)
    message: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)


class Judgment(Base):
    """v3: 비교 실험에서 znu가 넣기의 결과 하나(고칠 후보, 관련어, 예문)에 내린 판정."""
    __tablename__ = "judgment"
    __table_args__ = (UniqueConstraint("run_id", "target", "target_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("run.id", ondelete="CASCADE"))
    target: Mapped[str] = mapped_column(choice("target", values.JUDGMENT_TARGET))
    target_id: Mapped[int]
    verdict: Mapped[str] = mapped_column(choice("verdict", values.JUDGMENT_VERDICT))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)

    def __str__(self) -> str:
        return f"{self.target} {self.target_id}: {self.verdict}"


@event.listens_for(Session, "before_flush")
def task_mode_from_run(session: Session, flush_context: Any, instances: Any) -> None:
    """새 작업의 방식을 정하지 않았으면 그 작업을 올린 넣기의 방식을 따른다.

    넣기의 작업은 여러 곳(검사, 카테고리, 예문, 메모, 뒤따르는 작업)에서 올라가므로 한곳에서 맞춘다.
    """
    for task in session.new:
        if not isinstance(task, Task) or task.mode is not None:
            continue
        run = task.run
        if run is None and task.run_id is not None:
            run = session.get(Run, task.run_id)
        task.mode = run.mode if run is not None and run.mode is not None else "v2"


class TokenUse(Base):
    # 작업을 한 번 시도할 때마다 쓴 토큰. 오늘 쓴 양은 이 줄들을 09:00부터 더한 것이다.
    __tablename__ = "token_use"

    id: Mapped[int] = mapped_column(primary_key=True)
    task_id: Mapped[int | None] = mapped_column(ForeignKey("task.id", ondelete="SET NULL"))
    kind: Mapped[str]
    tokens: Mapped[int]
    used_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, index=True)
    # 토큰의 종류와 모델(0027). 작업꾼이 Hermes의 사용량 파일에서 읽어 알린 값이다. 예전 기록과 어림(죽인 Hermes)은
    # 비어 있다. 입력은 캐시를 뺀 것이고, 추론은 출력에 들어 있다(Hermes의 `CanonicalUsage`).
    # `tokens`는 Hermes가 센 합계 그대로이고 하루 한도는 그것만 더한다.
    attempt: Mapped[int | None]
    model: Mapped[str | None]
    input_tokens: Mapped[int | None]
    output_tokens: Mapped[int | None]
    cache_read_tokens: Mapped[int | None]
    cache_write_tokens: Mapped[int | None]
    reasoning_tokens: Mapped[int | None]

    task: Mapped[Task | None] = relationship()

    def __str__(self) -> str:
        return f"{self.kind} {self.tokens} ({self.used_at})"


class SuggestedCategory(Base):
    __tablename__ = "suggested_category"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(unique=True)
    # 근거가 된 단어. `[{"word": 단어 id, "surface": 표기}]`
    examples: Mapped[list[dict[str, Any]]] = mapped_column(JSON(none_as_null=True))
    status: Mapped[str] = mapped_column(
        choice("status", values.SUGGESTED_CATEGORY_STATUS), default="대기", server_default="대기",
    )

    def __str__(self) -> str:
        return self.name


class GrammarNote(EditedFields, ReviewFields, Base):
    """문법 노트 하나. `언어지식/문법/`의 파일 하나다. 명세 "데이터 모델"의 "문법 노트"."""
    __tablename__ = "grammar_note"

    id: Mapped[int] = mapped_column(primary_key=True)
    file: Mapped[str] = mapped_column(Text, unique=True)
    title: Mapped[str] = mapped_column(Text)
    source_hash: Mapped[str]

    items: Mapped[list["GrammarItem"]] = relationship(
        back_populates="note", cascade="all, delete-orphan", passive_deletes=True, order_by="GrammarItem.position",
    )

    def __str__(self) -> str:
        return self.title


class GrammarItem(EditedFields, ReviewFields, Base):
    """문형 하나. 문법 노트의 한 줄이다. 노트 안에서 문형의 글이 이름이다."""
    __tablename__ = "grammar_item"
    __table_args__ = (UniqueConstraint("note_id", "pattern"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    note_id: Mapped[int] = mapped_column(ForeignKey("grammar_note.id", ondelete="CASCADE"), index=True)
    theme: Mapped[str] = mapped_column(Text)
    position: Mapped[int]
    line: Mapped[int]
    pattern: Mapped[str] = mapped_column(Text)
    meaning: Mapped[str] = mapped_column(Text)
    # 검사에 올릴 때의 문형과 뜻의 지문. 지금 것과 다르면 다시 검사한다
    checked_hash: Mapped[str | None]
    # 한자 표기와 후리가나(39). 에이전트가 내고 사전으로 확인한 것이다. `detail_hash`는 그때의 문형의 지문이고,
    # 지금 문형의 것과 다르면 화면에 보이지 않고 다음 넣기가 다시 묻는다.
    kanji_forms: Mapped[list | None] = mapped_column(JSON(none_as_null=True))
    furigana: Mapped[list | None] = mapped_column(JSON(none_as_null=True))
    detail_hash: Mapped[str | None]
    # 익숙하지 않아 체크해 둔 문형(44). 문법 페이지의 별로 켜고 끈다. 넣기와 관리 화면은 건드리지 않는다
    marked: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    marked_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    note: Mapped[GrammarNote] = relationship(back_populates="items")

    def __str__(self) -> str:
        return self.pattern


class GrammarExample(EditedFields, Base):
    """문형의 예문(40). 에이전트가 쓰고 따로 다시 본다. 명세 "데이터 모델"의 "문형의 예문"."""
    __tablename__ = "grammar_example"

    id: Mapped[int] = mapped_column(primary_key=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("grammar_item.id", ondelete="CASCADE"), index=True)
    sentence: Mapped[str] = mapped_column(Text)
    # 문장의 조각. `[[글자, 읽기], ...]`이고 한자가 없는 조각의 읽기는 빈 글이다. 이으면 문장이다.
    pieces: Mapped[list] = mapped_column(JSON)
    korean: Mapped[str] = mapped_column(Text)
    written_by: Mapped[str] = mapped_column(choice("written_by", values.EXAMPLE_WRITTEN_BY))
    # 다시 보기(`check_grammar_example`)가 의심한 것. 화면에 "확인 필요"와 까닭이 보이고 "맞음"으로 끈다.
    unsure: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    unsure_reason: Mapped[str | None] = mapped_column(Text)
    # 다시 보기를 마쳤는가
    checked: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    # 예문을 쓸 때의 문형과 뜻의 지문. 지금 것과 다르면 다시 쓴다
    source_hash: Mapped[str | None]

    item: Mapped[GrammarItem] = relationship()

    def __str__(self) -> str:
        return self.sentence


class Fix(Base):
    """고칠 후보. 검사가 틀려 보인다고 올린 것 하나다. 명세 "데이터 모델"의 "고칠 후보"."""
    __tablename__ = "fix"
    __table_args__ = (
        CheckConstraint(
            "(kanji_id IS NOT NULL) + (word_id IS NOT NULL)"
            " + (grammar_item_id IS NOT NULL) + (grammar_note_id IS NOT NULL) = 1",
            name="one_target",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    kanji_id: Mapped[int | None] = mapped_column(ForeignKey("kanji.id", ondelete="CASCADE"), index=True)
    word_id: Mapped[int | None] = mapped_column(ForeignKey("word.id", ondelete="CASCADE"), index=True)
    grammar_item_id: Mapped[int | None] = mapped_column(
        ForeignKey("grammar_item.id", ondelete="CASCADE"), index=True,
    )
    grammar_note_id: Mapped[int | None] = mapped_column(
        ForeignKey("grammar_note.id", ondelete="CASCADE"), index=True,
    )
    field: Mapped[str] = mapped_column(choice("field", values.FIX_FIELD))
    current: Mapped[str | None] = mapped_column(Text)
    suggestion: Mapped[str | None] = mapped_column(Text)
    reason: Mapped[str] = mapped_column(Text)
    # 확인이 필요한 이유(`review_note`)에 이 후보가 보태는 글
    note: Mapped[str] = mapped_column(Text)
    found_by: Mapped[str] = mapped_column(choice("found_by", values.FIX_FOUND_BY))
    status: Mapped[str] = mapped_column(
        choice("status", values.FIX_STATUS), default="대기", server_default="대기", index=True,
    )
    fixed: Mapped[str | None] = mapped_column(Text)
    note_status: Mapped[str | None] = mapped_column(choice("note_status", values.FIX_NOTE_STATUS))
    # 노트의 자리. `[{"file": 파일, "line": 줄 번호, "before": 승인할 때의 줄, "after": 고친 줄}]`
    note_lines: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON(none_as_null=True))
    note_reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)
    decided_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    applied_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    kanji: Mapped[Kanji | None] = relationship()
    word: Mapped[Word | None] = relationship()
    grammar_item: Mapped[GrammarItem | None] = relationship()
    grammar_note: Mapped[GrammarNote | None] = relationship()

    @property
    def target(self) -> "Kanji | Word | GrammarItem | GrammarNote":
        """후보의 대상. 한자, 단어, 문형, 문법 노트 가운데 하나다."""
        return self.kanji or self.word or self.grammar_item or self.grammar_note

    def __str__(self) -> str:
        return f"{self.target} · {self.field} ({self.status})"


class QuizMiss(Base):
    """퀴즈에서 틀린 답 하나. 맞힌 것은 남기지 않는다. 명세 "데이터 모델"의 "퀴즈의 이력"."""
    __tablename__ = "quiz_miss"

    id: Mapped[int] = mapped_column(primary_key=True)
    word_id: Mapped[int] = mapped_column(ForeignKey("word.id", ondelete="CASCADE"), index=True)
    type: Mapped[str] = mapped_column(choice("type", values.QUIZ_TYPE))
    picked: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)
    # 그 뒤에 같은 유형에서 맞혔다. 이력의 목록에서 내려가지만 지우지는 않는다.
    cleared: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())

    word: Mapped[Word] = relationship()

    def __str__(self) -> str:
        return f"{self.word} · {self.type} ({self.picked})"


class QuizTally(Base):
    """유형마다 단어마다 푼 수와 맞힌 수. 명세 "데이터 모델"의 "퀴즈의 기록"."""
    __tablename__ = "quiz_tally"
    __table_args__ = (UniqueConstraint("word_id", "type"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    word_id: Mapped[int] = mapped_column(ForeignKey("word.id", ondelete="CASCADE"), index=True)
    type: Mapped[str] = mapped_column(choice("type", values.QUIZ_TYPE))
    asked: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    right: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, onupdate=utc_now)

    word: Mapped[Word] = relationship()

    def __str__(self) -> str:
        return f"{self.word} · {self.type} ({self.right}/{self.asked})"


class ReviewState(Base):
    """단어 하나의 복습 상태(간격 반복). 퀴즈에 한 번이라도 나온 단어만 줄이 있다. 명세 "데이터 모델"의 "복습 상태"."""
    __tablename__ = "review_state"

    id: Mapped[int] = mapped_column(primary_key=True)
    word_id: Mapped[int] = mapped_column(ForeignKey("word.id", ondelete="CASCADE"), unique=True)
    # 간격의 자리. 0이 처음 단계다. 간격은 `yomori.api.quiz_review.INTERVALS`에 있다.
    stage: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    # 다음 복습 날. 이날이 되면 오늘의 복습에 나온다. 날은 서버의 시각으로 센다. 맞혀도 이날 전이면 오르지 않는다.
    due: Mapped[date] = mapped_column(Date, index=True)
    # 기한이 된 채로 마지막에 푼 날. 하루 상한에 오늘 이미 푼 복습을 세는 데 쓴다. 기한 전에 푼 것과 처음 나온 것은 고치지 않는다.
    reviewed_on: Mapped[date | None] = mapped_column(Date, index=True)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, onupdate=utc_now)

    word: Mapped[Word] = relationship()

    def __str__(self) -> str:
        return f"{self.word} · {self.stage}단계 ({self.due})"


class ReviewSetting(Base):
    """오늘의 복습의 설정. 한 줄뿐이다(id 1). 명세 "데이터 모델"의 "복습 설정"."""
    __tablename__ = "review_setting"
    __table_args__ = (
        CheckConstraint("new_per_day BETWEEN 0 AND 100", name="new_per_day"),
        CheckConstraint("daily_cap BETWEEN 1 AND 500", name="daily_cap"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    # 날마다 오늘의 복습에 들이는 새 단어(아직 퀴즈에 나온 적이 없는 단어)의 수. 0이면 들이지 않는다.
    new_per_day: Mapped[int] = mapped_column(Integer, default=10, server_default="10")
    # 하루에 내는 복습(기한이 된 단어)의 수의 상한. 넘는 것은 다음 날로 간다. 새 단어는 따로 센다.
    daily_cap: Mapped[int] = mapped_column(Integer, default=50, server_default="50")
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now, onupdate=utc_now)

    def __str__(self) -> str:
        return f"새 단어 {self.new_per_day} · 상한 {self.daily_cap}"


class ReviewNewWord(Base):
    """그날 오늘의 복습에 들인 새 단어 하나. 같은 날 다시 열어도 더 들이지 않도록 남긴다. 명세 "데이터 모델"의 "복습 설정"."""
    __tablename__ = "review_new_word"
    __table_args__ = (UniqueConstraint("word_id", "day"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    word_id: Mapped[int] = mapped_column(ForeignKey("word.id", ondelete="CASCADE"), index=True)
    # 들인 날(서버의 시각). 지난 날의 줄은 다음에 들일 때 지운다.
    day: Mapped[date] = mapped_column(Date, index=True)

    word: Mapped[Word] = relationship()

    def __str__(self) -> str:
        return f"{self.word} ({self.day})"


class Recommendation(Base):
    """추천을 한 번 받은 것. 씨앗과 그 작업이다. 명세 "데이터 모델"의 "추천의 기록"."""
    __tablename__ = "recommendation"

    id: Mapped[int] = mapped_column(primary_key=True)
    # 씨앗을 종류와 id의 차례로 늘어놓은 글(`category:3,word:950`). 같은 씨앗의 추천을 모을 때 쓴다.
    seed_key: Mapped[str] = mapped_column(String, index=True)
    # 고른 차례의 씨앗. `[{"kind": "word", "id": 950, "label": "説明"}]`. 이름은 그때의 것이다.
    seeds: Mapped[list[dict[str, Any]]] = mapped_column(JSON(none_as_null=True))
    task_id: Mapped[int | None] = mapped_column(ForeignKey("task.id", ondelete="SET NULL"))
    # 걸러져 보이지 않은 추천과 그 까닭. `[{"surface": …, "reading": …, "reason": …}]`
    dropped: Mapped[list[dict[str, Any]]] = mapped_column(
        JSON(none_as_null=True), default=list, server_default="[]",
    )
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utc_now)

    task: Mapped[Task | None] = relationship()

    def __str__(self) -> str:
        return f"추천 {self.id} ({self.seed_key})"


class RecommendationItem(Base):
    """받은 추천 하나. 등록했으면 그 단어와 화면 입력의 줄이 붙는다."""
    __tablename__ = "recommendation_item"
    __table_args__ = (UniqueConstraint("recommendation_id", "position"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    recommendation_id: Mapped[int] = mapped_column(ForeignKey("recommendation.id", ondelete="CASCADE"))
    position: Mapped[int]
    surface: Mapped[str]
    # 사전의 읽기다. 등록할 때 이 읽기를 그대로 보낸다.
    reading: Mapped[str]
    glosses: Mapped[list[str]] = mapped_column(JSON(none_as_null=True))
    reason: Mapped[str] = mapped_column(Text)
    registered_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    word_id: Mapped[int | None] = mapped_column(ForeignKey("word.id", ondelete="SET NULL"))
    intake_id: Mapped[int | None] = mapped_column(ForeignKey("intake.id", ondelete="SET NULL"))

    recommendation: Mapped[Recommendation] = relationship()
    word: Mapped[Word | None] = relationship()
    intake: Mapped[Intake | None] = relationship()

    def __str__(self) -> str:
        return f"{self.surface} {self.reading}"

PARENTHETICAL = re.compile(r"\([^()（）]*\)|（[^()（）]*）")


def make_gloss_key(gloss: str) -> str:
    reduced = gloss
    while (stripped := PARENTHETICAL.sub("", reduced)) != reduced:
        reduced = stripped
    return " ".join(reduced.split()) or " ".join(gloss.split())


@event.listens_for(WordGloss, "before_insert")
@event.listens_for(WordGloss, "before_update")
def set_gloss_key(_mapper, _connection, gloss: WordGloss) -> None:
    if gloss.gloss is not None:
        gloss.gloss_key = make_gloss_key(gloss.gloss)


@event.listens_for(WordRelation, "before_insert")
@event.listens_for(WordRelation, "before_update")
def order_word_pair(_mapper, _connection, relation: WordRelation) -> None:
    a, b = relation.word_a_id, relation.word_b_id
    if a is not None and b is not None and a > b:
        relation.word_a_id, relation.word_b_id = b, a
        session = inspect(relation).session
        session.info.setdefault("ordered_word_relations", set()).add(relation)


@event.listens_for(Session, "after_flush_postexec")
def reload_ordered_word_relations(session, _context) -> None:
    # 저장한 FK를 기준으로 두 관계를 다시 읽는다.
    for relation in session.info.pop("ordered_word_relations", ()):
        session.expire(relation, ["word_a", "word_b"])


@event.listens_for(Session, "after_soft_rollback")
def clear_ordered_word_relations(session, _transaction) -> None:
    session.info.pop("ordered_word_relations", None)

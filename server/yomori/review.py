"""고칠 후보를 만들고 닫는다. 검사(코드와 에이전트)가 틀려 보인다고 올린 것이 후보 하나다.

값은 여기서 고치지 않는다. 고치는 것은 내가 승인했을 때이고 `yomori/notefix.py`가 한다.
단어와 한자의 `needs_review`는 열린 후보가 있다는 표시이고, `review_note`는 열린 후보의 글을 이은 것이다.
"""
from sqlalchemy import select
from sqlalchemy.orm import Session, object_session

from yomori.db import utc_now
from yomori.importer.readings import infer_reading_types
from yomori.models import Example, Fix, GrammarItem, GrammarNote, Kanji, KanjiReading, Word, WordGloss, WordKanji

# 값을 고칠 수 있는 칸. 나머지(줄, 그 밖)는 보여 주기만 하고 "맞음"으로 닫는다.
# 붙는 꼴과 예문은 표현에만 있다. 예문은 여럿이라 후보마다 그때의 값(`current`)이 어느 예문인지를 가리킨다.
# 문형은 문법 노트의 문형에만 있다. 문형의 뜻은 노트에 적힌 한 덩어리 글이다.
VALUE_FIELDS = ("읽기", "뜻", "표기", "붙는 꼴", "예문", "문형")
EXAMPLE = "예문"
OPEN = "대기"
CONFLICT = "뜻이 카드마다 다르다: "
READING_TYPE_UNSURE = "읽기 종류를 에이전트가 확신하지 못했다"
MEANING_UNSURE = "뜻을 에이전트가 확신하지 못했다"
NO_TITLE_MEANING = "제목에 뜻이 없다"
NO_GLOSS = "뜻이 없다"
DICTIONARY_READING = "사전의 읽기: "
OTHER_MEANING = "카드의 뜻이 지금 뜻과 다르다: "
AGENT_MEANING = "한자 에이전트가 본 뜻이 지금 뜻과 다르다: "
SOUND_NOT_LISTED = "에이전트가 넣은 뜻의 음이 한자 사전의 한국어 음에 없다: "

Target = Word | Kanji | GrammarItem | GrammarNote
TARGET_COLUMNS = {
    Word: Fix.word_id, Kanji: Fix.kanji_id, GrammarItem: Fix.grammar_item_id, GrammarNote: Fix.grammar_note_id,
}


def target_filter(target: Target):
    return TARGET_COLUMNS[type(target)] == target.id


def fixes_of(session: Session, target: Target, *, only_open: bool = False) -> list[Fix]:
    if target.id is None:
        return []
    query = select(Fix).where(target_filter(target)).order_by(Fix.id)
    if only_open:
        query = query.where(Fix.status == OPEN)
    return list(session.scalars(query))


def gloss_text(session: Session, word: Word) -> str:
    if word.id is None:
        return ""
    return ", ".join(session.scalars(
        select(WordGloss.gloss).where(WordGloss.word_id == word.id).order_by(WordGloss.position, WordGloss.id)
    ))


def example_values(session: Session, word: Word) -> list[str]:
    """노트에서 읽은 예문의 값(`일본어 / 한국어`). 노트에 적힌 순서다."""
    if word.id is None:
        return []
    rows = session.execute(
        select(Example.sentence, Example.korean).where(Example.word_id == word.id, Example.note_order.is_not(None))
        .order_by(Example.note_order, Example.id)
    )
    return [f"{sentence} / {korean}" if korean else sentence for sentence, korean in rows]


def current_value(session: Session, target: Target, field: str, fix: Fix | None = None) -> str | None:
    """그 칸의 지금 값. 값이 없는 칸(줄, 그 밖)은 None이다.

    예문은 후보가 가리키는 예문(`fix.current`)이 아직 있으면 그 값이고, 없으면 빈 글이다.
    """
    if isinstance(target, Kanji):
        return (target.meaning or "") if field == "뜻" else None
    if isinstance(target, GrammarNote):
        return None
    if isinstance(target, GrammarItem):
        return {"문형": target.pattern, "뜻": target.meaning}.get(field)
    if field == "읽기":
        return target.reading
    if field == "표기":
        return target.surface
    if field == "뜻":
        return gloss_text(session, target)
    if field == "붙는 꼴":
        return target.pattern or ""
    if field == EXAMPLE:
        current = fix.current if fix is not None else None
        return current if current in example_values(session, target) else ""
    return None


def same_spot(fix: Fix, other: Fix) -> bool:
    """두 후보가 같은 값을 의심했는가. 예문은 같은 예문이어야 한다."""
    return other.field == fix.field and (fix.field != EXAMPLE or other.current == fix.current)


def sync_review(session: Session, target: Target, *, keep_note: bool = True) -> None:
    """`needs_review`와 `review_note`를 열린 후보에 맞춘다.

    열린 후보가 없으면 글은 마지막 것이 남는다. 검사를 처음부터 다시 할 때(`keep_note`를 끈다)만 비운다.
    """
    session.flush()
    notes = [fix.note for fix in fixes_of(session, target, only_open=True)]
    target.needs_review = bool(notes)
    if notes or not keep_note:
        target.review_note = " / ".join(dict.fromkeys(notes)) or None


def suspect(
    session: Session, target: Target, field: str, reason: str, *, found_by: str,
    suggestion: str | None = None, note: str | None = None, current: str | None = None,
    glosses: str | None = None, same_suggestion: bool = False,
) -> Fix | None:
    """후보를 하나 올린다. 올리지 않았으면 None이다.

    - 내가 고친 줄(`edited`)에는 올리지 않는다.
    - 같은 칸에 같은 이유의 열린 후보가 있으면 다시 올리지 않는다.
    - 내가 "맞음"으로 닫은 값, 내가 고쳐 넣은 값이 지금 값과 같으면 다시 의심하지 않는다.
    `glosses`는 방금 넣은 뜻이다. 아직 데이터베이스에서 읽을 수 없을 때 준다.
    `same_suggestion`을 켜면 같은 쪽(`found_by`)이 같은 칸에 같은 제안으로 올린 열린 후보도 같은 것으로 본다.
    에이전트는 다시 시킬 때마다 이유의 글을 다르게 적으므로 이유로는 같은 후보를 가리지 못한다.
    """
    if target.edited:
        return None
    reason = reason.strip()
    suggestion = (suggestion or "").strip() or None
    if current is None:
        current = glosses if field == "뜻" and glosses is not None else current_value(session, target, field)
    for fix in fixes_of(session, target):
        if fix.field != field or (field == EXAMPLE and fix.current != current and fix.fixed != current):
            continue
        if fix.status == OPEN and fix.reason == reason:
            return None
        if same_suggestion and fix.status == OPEN and fix.found_by == found_by and fix.suggestion == suggestion:
            return None
        if fix.status == "맞음" and (fix.current == current if field in VALUE_FIELDS else fix.reason == reason):
            return None
        if fix.status == "고침" and field in VALUE_FIELDS and fix.fixed == current:
            return None
    fix = Fix(
        field=field, current=current, suggestion=suggestion, reason=reason, note=note or reason,
        found_by=found_by, status=OPEN,
    )
    if isinstance(target, Word):
        fix.word = target
    elif isinstance(target, Kanji):
        fix.kanji = target
    elif isinstance(target, GrammarItem):
        fix.grammar_item = target
    else:
        fix.grammar_note = target
    session.add(fix)
    sync_review(session, target)
    return fix


def propose_meaning(
    session: Session, kanji: Kanji, meaning: str, korean: list[str] | None, *,
    found_by: str = "코드", why: str | None = None,
) -> Fix | None:
    """한자의 뜻이 지금 뜻과 다르게 들어왔다. 지금 뜻은 두고 고칠 후보로 올린다. 올리지 않았으면 None이다.

    명세 "v3 워크플로" 4(2026-12-13): 바꿔야 하거나 불확실하면 지금 값을 두고 지금 뜻, 새 뜻, 근거, 제안을 올려
    내가 정한다. 근거는 한자 사전의 한국어 음(`korean`, 사전에 없으면 None)이다. 새 뜻이 적절한지는 아직 가리지 않는다.
    - 내가 고친 한자(`edited`)에는 올리지 않는다. 넣는 쪽이 "남겼다"로 알린다.
    - 같은 (한자, 새 뜻) 후보가 이미 있으면 닫힌 것이라도 다시 올리지 않는다. 같은 자료를 다시 넣어도 그대로다.
      다만 카드의 뜻은 내가 적은 자료라서, 에이전트가 올렸다가 닫힌 후보와 같다는 까닭으로 묻히지 않는다.
      카드에서 온 후보와 견주고, 에이전트의 후보는 열려 있을 때만 같은 것으로 본다.
    `found_by`와 `why`는 한자 에이전트(`set_kanji_meaning`)가 올릴 때의 것이다. `why`는 에이전트가 적은 까닭이다.
    - 에이전트의 후보는 내가 지금 뜻을 "맞음"으로 닫았거나 고쳐 넣었으면 올리지 않는다(`suspect`와 같다).
    """
    if kanji.edited:
        return None
    meaning = " ".join(meaning.split())
    current = kanji.meaning or ""
    if not meaning or meaning == " ".join(current.split()):
        return None
    for fix in fixes_of(session, kanji):
        if fix.field != "뜻":
            continue
        if fix.suggestion == meaning and (why or fix.status == OPEN or fix.reason.startswith(OTHER_MEANING)):
            return None
        # 에이전트의 후보만: 내가 지금 뜻을 맞다고 닫았거나 고쳐 넣었으면 다시 의심하지 않는다.
        # 카드의 뜻은 내가 적은 자료라서 새 뜻이면 다시 올린다.
        if why and fix.status == "맞음" and " ".join((fix.current or "").split()) == " ".join(current.split()):
            return None
        if why and fix.status == "고침" and " ".join((fix.fixed or "").split()) == " ".join(current.split()):
            return None
    if korean is None:
        basis = "한자 사전에 없는 글자다"
    elif korean:
        basis = f"한자 사전의 한국어 음: {', '.join(korean)}"
    else:
        basis = "한자 사전에 한국어 음이 없다"
    if why:
        reason, note = f"{AGENT_MEANING}{meaning}. {why}. {basis}", f"{AGENT_MEANING}{meaning}"
    else:
        reason, note = f"{OTHER_MEANING}{meaning}. {basis}", f"{OTHER_MEANING}{meaning}"
    fix = Fix(
        kanji=kanji, field="뜻", current=current, suggestion=meaning, reason=reason, note=note,
        found_by=found_by, status=OPEN,
    )
    session.add(fix)
    sync_review(session, kanji)
    return fix


def flag(target: Target, note: str) -> Fix | None:
    """칸을 가리지 않는 의심을 올린다. 에이전트가 확신하지 못했다는 알림 같은 것이다.

    뜻을 확신하지 못했다는 알림만은 뜻의 후보로 올린다. 띠에서 뜻을 고쳐 넣을 수 있다.
    """
    field = "뜻" if note == MEANING_UNSURE else "그 밖"
    return suspect(object_session(target), target, field, note, found_by="에이전트")


def drop_open(session: Session, target: Target, *, found_by: str | None = None, field: str | None = None) -> None:
    """열린 후보를 지운다. 노트에서 그 단어가 바뀌어 검사를 다시 할 때 쓴다. 닫힌 것은 남는다."""
    for fix in fixes_of(session, target, only_open=True):
        if (found_by is None or fix.found_by == found_by) and (field is None or fix.field == field):
            session.delete(fix)
    sync_review(session, target, keep_note=False)


def drop_reason(session: Session, target: Target, field: str, reason: str) -> None:
    """그 칸에 그 이유로 올린 열린 후보를 지운다. 의심한 까닭이 사라졌을 때 쓴다. 닫힌 것은 남는다."""
    stale = [fix for fix in fixes_of(session, target, only_open=True) if fix.field == field and fix.reason == reason]
    for fix in stale:
        session.delete(fix)
    if stale:
        sync_review(session, target)


def drop_other_meanings(session: Session, kanji: Kanji, keep: str | None) -> None:
    """카드가 더는 적지 않은 새 뜻의 열린 후보를 지운다. `keep`은 카드가 지금 적은 다른 뜻이다(없으면 None).

    카드의 뜻이 지금 뜻과 같아졌거나 또 다른 뜻으로 바뀌면 앞의 후보는 근거가 없다. 내가 닫은 것은 남는다.
    """
    stale = [
        fix for fix in fixes_of(session, kanji, only_open=True)
        if fix.field == "뜻" and fix.reason.startswith(OTHER_MEANING) and fix.suggestion != keep
    ]
    for fix in stale:
        session.delete(fix)
    if stale:
        sync_review(session, kanji)


def confirm(session: Session, fix: Fix) -> None:
    """"맞음". 후보를 닫는다. 같은 칸의 값을 의심한 다른 열린 후보도 함께 닫는다.

    맞다고 한 것은 화면에 보인 값, 곧 그 칸의 지금 값이다. 후보를 올린 뒤에 값이 달라졌을 수 있으므로
    닫을 때 지금 값을 적어 둔다. 그 값이 그대로이면 다시 의심하지 않는다.
    """
    target = fix.target
    now = utc_now()
    value = fix.field in VALUE_FIELDS
    current = current_value(session, target, fix.field, fix) if value else None
    for other in fixes_of(session, target, only_open=True):
        if other.id == fix.id or (value and same_spot(fix, other)):
            other.status, other.decided_at = "맞음", now
            if value and fix.field != EXAMPLE:
                other.current = current
    sync_review(session, target)


def fixed_after(session: Session, word: Word, fields: tuple[str, ...], when) -> bool:
    """그 뒤에 내가 이 칸을 고쳤는가. 받아 간 작업의 옛 값 기준 답을 넣지 않으려고 본다."""
    return any(
        fix.status == "고침" and fix.field in fields and fix.decided_at is not None and fix.decided_at >= when
        for fix in fixes_of(session, word)
    )


def confirm_all(session: Session, target: Target) -> None:
    now = utc_now()
    for fix in fixes_of(session, target, only_open=True):
        fix.status, fix.decided_at = "맞음", now
        if fix.field in VALUE_FIELDS and fix.field != EXAMPLE:
            fix.current = current_value(session, target, fix.field)
    session.flush()
    target.needs_review = False


def scan_misplaced(session: Session) -> int:
    """음독 아래에 적힌 훈독 단어처럼 다른 섹션으로 옮겨야 해 보이는 줄을 찾아 후보로 올린다.

    카드에 적힌 단어의 연결(카드의 섹션이 읽기 종류를 정했다)을 그 카드의 음과 훈으로 다시 맞춰 본다.
    `python -m yomori.importer.agreement`의 첫 갈래와 같은 대조다. 음독과 훈독이 뒤바뀐 것만 올린다.
    `특`은 책이 일부러 그렇게 실은 것이어서 올리지 않는다. 보여 주기만 하고 고치지 않는다.
    """
    readings: dict[str, list[tuple[str, str, str]]] = {}
    for char, kind, reading, surface in session.execute(
        select(Kanji.char, KanjiReading.kind, KanjiReading.reading, KanjiReading.surface)
        .join(KanjiReading).where(Kanji.status == "등록").order_by(KanjiReading.id)
    ):
        readings.setdefault(char, []).append((kind, reading, surface))

    found: dict[tuple[int, str], tuple[Word, str, str]] = {}
    rows = session.execute(
        select(Word, WordKanji.position, WordKanji.reading_type, Kanji.char)
        .join(WordKanji, WordKanji.word_id == Word.id).join(Kanji, Kanji.id == WordKanji.kanji_id)
        .where(WordKanji.card_order.is_not(None), WordKanji.reading_type.in_(("음독", "훈독")))
        .order_by(WordKanji.id)
    )
    for word, position, section, char in rows:
        if char not in readings:
            continue
        # 소리가 바뀐 꼴은 보지 않는다. 그대로 맞는 것만으로 가려야 틀리게 올리는 일이 없다.
        guess = infer_reading_types(word.surface, word.reading, readings).get(position - 1)
        if guess in ("음독", "훈독") and guess != section:
            reason = f"{char} 카드의 {section} 아래에 적혀 있다. 카드의 음과 훈으로 보면 {guess}이다"
            found[word.id, reason] = word, section, guess

    made = 0
    stale = session.scalars(select(Fix).where(Fix.field == "줄", Fix.status == OPEN, Fix.word_id.is_not(None)))
    for fix in list(stale):
        if (fix.word_id, fix.reason) not in found:
            word = fix.word
            session.delete(fix)
            sync_review(session, word, keep_note=False)
    for (_, reason), (word, section, guess) in found.items():
        made += suspect(session, word, "줄", reason, found_by="코드", current=section, suggestion=guess) is not None
    return made

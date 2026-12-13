"""v3: 에이전트가 MCP로 부르는 도구의 본체. 주소는 `yomori/api/tools.py`, MCP 층은 `yomori/mcp/`에 있다.

도구는 모두 작업 하나(`task_id`) 안에서 불린다. 진행 중인 작업이 아니면 아무것도 쓰지 않고 409다.
부를 때마다 `tool_call`에 한 줄을 남기고, 한 작업의 호출이 `call_limit`번(60, B의 `card_agent`는 150)을 넘으면 그 작업을 실패로 닫는다.
거절(인자가 틀렸다, 그런 단어가 없다)은 예외가 아니라 `ok: false`와 이유로 돌려준다. 에이전트가 읽고 고칠 수 있게다.

에이전트에게 내가 적은 값(표기, 읽기, 뜻)을 바꾸는 도구는 주지 않는다.
"""
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

# queue가 kinds를 먼저 불러야 example을 부를 수 있다(kinds와 example이 서로 부른다).
from yomori.agent.queue import settle  # isort: skip
from yomori import review
from yomori.agent.example import (
    conjugates, has_hangul, has_kana, is_hiragana, resolve, surface_stem, surfaces_of,
)
from yomori.config import Settings
from yomori.db import utc_now
from yomori.importer.example import EXAMPLES_PER_WORD, examples_of, standing, word_hash
from yomori.importer.expressions import is_expression
from yomori.importer.relate import find_candidates, load_vocabulary
from yomori.jmdict.lookup import lookup_with_connection, open_dictionary
from yomori.jmdict.pos import pos_names
from yomori.kanjidic.lookup import has_kanji_dictionary, lookup_kanji as lookup_kanji_entries
from yomori.models import Example, Kanji, KanjiReading, Task, ToolCall, Word, WordGloss, WordKanji, WordRelation
from yomori.trace import current_attempt

# 작업 하나에 도구를 부를 수 있는 위. 넘으면 그 작업은 실패로 끝난다.
TOOL_CALL_LIMIT = 60
TOO_MANY_CALLS = f"도구 호출이 {TOOL_CALL_LIMIT}번을 넘었다"
# B의 카드당 에이전트는 B-2부터 단어마다 예문을 셋 넣는다(add_example만 단어마다 세 번). 단어 9개인 카드가
# 61번을 불러 60에 걸렸다(2026-12-08 실험실). 단어마다 7번쯤이라 단어 20개 안팎까지 들게 150이다.
TOOL_CALL_LIMITS = {"card_agent": 150}


def call_limit(kind: str) -> int:
    return TOOL_CALL_LIMITS.get(kind, TOOL_CALL_LIMIT)


def too_many_calls(kind: str) -> str:
    return f"도구 호출이 {call_limit(kind)}번을 넘었다"
# 도구를 부를 수 있는 작업의 방식. v2의 작업은 도구를 쓰지 않는다.
AGENT_TOOL_MODES = ("A", "B")
# 사전의 영어 뜻은 항목마다 이만큼까지 싣는다
ENGLISH_SENSES = 6


class Refused(Exception):
    """도구가 일을 하지 않았다. 이유를 에이전트에게 돌려준다."""


@dataclass(frozen=True)
class ToolResponse:
    status: int
    body: dict[str, Any]


@dataclass(frozen=True)
class Tool:
    function: Callable[..., Any]
    # 인자 이름과 종류. task_id는 모든 도구가 받으므로 적지 않는다.
    arguments: dict[str, type | tuple[type, ...]]
    # 이 종류의 작업에서만 부를 수 있다. None이면 아무 작업에서나 부른다.
    kinds: frozenset[str] | None = None
    # 사람이 읽을 갈래(보기, 쓰기)와 한 줄 설명. 명세 "v3 에이전트 지시문"의 "에이전트의 도구"를 글자 그대로 옮긴다.
    # 관리 화면의 에이전트 흐름이 `GET /api/tools`로 받아 도구 이름 곁에 적는다. 없으면 화면은 이름만 보인다.
    use: str | None = None
    about: str | None = None


@dataclass
class Context:
    session: Session
    settings: Settings
    task: Task


TOOLS: dict[str, Tool] = {}


def tool(
    arguments: dict[str, type | tuple[type, ...]], kinds: set[str] | None = None, *,
    use: str | None = None, about: str | None = None,
):
    def register(function: Callable[..., Any]) -> Callable[..., Any]:
        TOOLS[function.__name__] = Tool(function, arguments, frozenset(kinds) if kinds else None, use, about)
        return function
    return register


def catalog() -> list[dict[str, str | None]]:
    """도구마다 이름, 갈래(보기, 쓰기), 한 줄 설명. 관리 화면의 에이전트 흐름이 읽는다."""
    return [{"name": name, "use": entry.use, "about": entry.about} for name, entry in TOOLS.items()]


def record_call(
    session: Session, task: Task, tool: str, arguments: Any, ok: bool, message: str | None, result: Any = None,
) -> None:
    """도구 호출 한 번. 몇 번째 시도에서 불렀는지와 도구가 돌려준 result를 함께 남긴다(에이전트 흐름)."""
    session.add(ToolCall(
        task_id=task.id, tool=tool, arguments=arguments, ok=ok, message=message, result=result,
        attempt=current_attempt(session, task),
    ))
    session.flush()


def failure(status: int, code: str, message: str) -> ToolResponse:
    return ToolResponse(status, {"ok": False, "result": None, "code": code, "message": message})


def is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def matches(value: Any, kind: type) -> bool:
    if kind is int:
        return is_int(value)
    if kind is type(None):
        return value is None
    return isinstance(value, kind)


def check_arguments(spec: dict[str, type | tuple[type, ...]], arguments: dict[str, Any]) -> None:
    unknown = sorted(set(arguments) - set(spec))
    if unknown:
        raise Refused(f"모르는 인자: {', '.join(unknown)}")
    for name, kind in spec.items():
        if name not in arguments:
            raise Refused(f"인자 {name}가 없다")
        kinds = kind if isinstance(kind, tuple) else (kind,)
        if not any(matches(arguments[name], one) for one in kinds):
            raise Refused(f"인자 {name}의 종류가 틀렸다")


def run_tool(session: Session, settings: Settings, name: str, body: Any) -> ToolResponse:
    """도구 하나를 부른다. 주소(`POST /api/tools/{name}`)가 이것을 부른다."""
    if not isinstance(body, dict) or not is_int(body.get("task_id")):
        return failure(400, "bad_request", "본문은 task_id(정수)가 든 JSON 객체다")
    entry = TOOLS.get(name)
    if entry is None:
        return failure(404, "unknown_tool", f"그런 도구가 없다: {name}")
    task_id = body["task_id"]
    # 먼저 그 작업의 줄을 고쳐 쓰기 잠금을 잡는다. 동시에 온 호출은 차례로 들어와 호출 수를 함께 세지 않는다.
    held = session.execute(
        update(Task).where(Task.id == task_id, Task.status == "진행 중").values(status=Task.status)
    ).rowcount
    task = session.get(Task, task_id)
    if task is None:
        session.rollback()
        return failure(404, "not_found", "그런 작업이 없다")
    if not held:
        status = task.status
        session.rollback()
        return failure(409, "task_not_active", f"진행 중인 작업이 아니다. 지금 상태는 {status}")
    # 도구는 v3 방식(A, B)의 작업에서만 부른다. 다른 작업의 번호를 잘못 대면 그 작업에 쓰지 않는다.
    if task.mode not in AGENT_TOOL_MODES:
        session.rollback()
        return failure(409, "task_not_active", f"도구를 부를 수 있는 작업이 아니다. 방식이 {task.mode}다")
    arguments = {key: value for key, value in body.items() if key != "task_id"}

    # 호출 수는 이번 시도(받아 간 때부터)만 센다. 다시 시킨 작업은 앞 시도의 호출을 물려받지 않는다.
    counted = select(func.count()).select_from(ToolCall).where(ToolCall.task_id == task_id)
    if task.claimed_at is not None:
        counted = counted.where(ToolCall.created_at >= task.claimed_at)
    if session.scalar(counted) >= call_limit(task.kind):
        reason = too_many_calls(task.kind)
        record_call(session, task, name, arguments, False, reason)
        settle(session, task, "실패", utc_now(), reason)
        session.commit()
        return failure(429, "too_many_calls", reason)
    if entry.kinds is not None and task.kind not in entry.kinds:
        record_call(session, task, name, arguments, False, "이 작업에서는 부를 수 없는 도구다")
        session.commit()
        return failure(403, "not_allowed", f"{task.kind} 작업에서는 {name}을 부를 수 없다")

    try:
        check_arguments(entry.arguments, arguments)
        result = entry.function(Context(session, settings, task), **arguments)
    except Refused as exc:
        return refused(session, task_id, name, arguments, str(exc))
    except Exception as exc:  # noqa: BLE001
        # 거절이 아닌 오류(사전 파일이 없다 따위)도 기록하고 같은 모양으로 돌려준다. 쓰던 것은 되돌린다.
        return refused(session, task_id, name, arguments, f"도구가 오류를 냈다: {exc!r}")
    record_call(session, task, name, arguments, True, None, result)
    session.commit()
    return ToolResponse(200, {"ok": True, "result": result, "message": None})


def refused(session: Session, task_id: int, name: str, arguments: dict[str, Any], message: str) -> ToolResponse:
    """도구가 일을 하지 않았다. 쓰던 것을 되돌리고, 그 호출을 `ok: false`로 남긴다."""
    session.rollback()
    record_call(session, session.get(Task, task_id), name, arguments, False, message)
    session.commit()
    return ToolResponse(200, {"ok": False, "result": None, "message": message})


# 읽기 도구 (A와 B가 함께 쓴다)

def glosses_of(session: Session, word_id: int) -> list[str]:
    return list(session.scalars(
        select(WordGloss.gloss).where(WordGloss.word_id == word_id).order_by(WordGloss.position, WordGloss.id)
    ))


def get_word(session: Session, word_id: int) -> Word:
    word = session.get(Word, word_id)
    if word is None:
        raise Refused(f"그런 단어가 없다: {word_id}")
    return word


@tool(
    {"surface": str},
    use="보기", about="사전에서 단어의 읽기, 품사, 뜻을 찾고 단어장에 같은 표기가 있는지 본다",
)
def lookup_word(context: Context, surface: str) -> dict[str, Any]:
    """사전(JMdict)의 읽기, 품사, 영어 뜻과, 단어장에 같은 표기가 있으면 그 단어."""
    surface = surface.strip()
    if not surface:
        raise Refused("표기가 비어 있다")
    with open_dictionary(context.settings.dictionary_path) as connection:
        candidates = lookup_with_connection(surface, connection)
    dictionary = [{
        "reading": candidate.reading,
        "pos": ", ".join(pos_names(candidate.pos)),
        "en": [", ".join(glosses) for glosses in candidate.glosses[:ENGLISH_SENSES]],
    } for candidate in candidates]
    words = [
        {"id": word.id, "reading": word.reading, "glosses": glosses_of(context.session, word.id)}
        for word in context.session.scalars(select(Word).where(Word.surface == surface).order_by(Word.id))
    ]
    return {"dictionary": dictionary, "words": words}


@tool(
    {"char": str},
    use="보기", about="한자의 음훈, 한국어 음, 단어장의 카드를 본다",
)
def lookup_kanji(context: Context, char: str) -> dict[str, Any]:
    """한자 사전(KANJIDIC2)의 음과 훈, 한국어 음, 단어장의 카드(뜻과 음훈).

    한자 사전의 영어 뜻은 이 앱의 사전 파일에 넣지 않아서 `meaning_en`은 비어 있다.
    """
    char = char.strip()
    if len(char) != 1:
        raise Refused("한자는 한 글자다")
    with open_dictionary(context.settings.dictionary_path) as connection:
        entry = lookup_kanji_entries([char], connection).get(char) if has_kanji_dictionary(connection) else None
    kanji = context.session.scalar(select(Kanji).where(Kanji.char == char))
    card = None
    if kanji is not None:
        readings = context.session.scalars(
            select(KanjiReading).where(KanjiReading.kanji_id == kanji.id).order_by(KanjiReading.id)
        )
        card = {
            "meaning": kanji.meaning, "status": kanji.status,
            "readings": [
                {"kind": row.kind, "reading": row.reading, **({"surface": row.surface} if row.surface else {})}
                for row in readings
            ],
        }
    return {
        "on": entry.on if entry else [], "kun": entry.kun if entry else [], "meaning_en": [],
        "korean": entry.korean if entry else [], "card": card,
    }


@tool(
    {"word_id": int},
    use="보기", about="단어장에서 관련어 후보(같은 한자, 겹치는 뜻, 같은 카테고리)를 찾는다",
)
def find_related(context: Context, word_id: int) -> list[dict[str, Any]]:
    """관련 단어의 후보. 넣기의 `relate`가 모으는 후보와 같은 모양이다(뜻, 카테고리, 한자가 겹치는 단어).

    이미 이어진 짝만 뺀다. 넣기의 후보와 달리 다른 `relate` 작업이 보고 있는 짝은 빼지 않는다.
    에이전트가 더 알아보려고 부르는 것이어서, 대기 중인 작업이 있다고 후보를 숨기면 아무것도 보지 못한다.
    """
    get_word(context.session, word_id)
    vocabulary = load_vocabulary(context.session)
    vocabulary.seen = {tuple(row) for row in context.session.execute(
        select(WordRelation.word_a_id, WordRelation.word_b_id)
    )}
    return [{
        "id": other, "surface": vocabulary.words[other].surface, "reading": vocabulary.words[other].reading,
        "glosses": vocabulary.glosses.get(other, []), "why": why,
    } for other, why in find_candidates(vocabulary, word_id, set())]


def example_forms(surface: str, sentence: str, pos: str | None) -> list[str]:
    """문장에서 그 단어의 자리로 볼 글. 활용하는 말은 앞부분 뒤에 히라가나가 이어진 꼴들을 긴 것부터 낸다."""
    if not conjugates(surface, pos):
        return [""]
    forms = []
    for part in surfaces_of(surface):
        stem = surface_stem(part)
        start = sentence.find(stem) if stem else -1
        while start >= 0:
            end = start + len(stem)
            while end < len(sentence) and is_hiragana(sentence[end]):
                end += 1
            forms += [sentence[start:stop] for stop in range(end, start + len(stem) - 1, -1) if stop > start]
            start = sentence.find(stem, start + 1)
    return list(dict.fromkeys(forms)) or [surface]


def judge_example(word: Word, sentence: str, reading: str) -> tuple[bool, list[str], dict[str, Any] | None]:
    """예문 하나를 넣기의 예문 거르기(`agent/example.py`의 `resolve`)와 같은 규칙으로 본다.

    (통과했는가, 이유, 넣을 값)이다. 넣을 값은 다듬은 읽기, 그 단어의 자리, 확신하지 못했는가다.
    """
    row = {"surface": word.surface, "reading": word.reading, "pos": word.pos or ""}
    sentence, reading = sentence.strip(), "".join(reading.split())
    reasons: list[str] = []
    for form in example_forms(word.surface, sentence, word.pos):
        answer = {"sentence": sentence, "reading": reading, "korean": "검사", "form": form, "unsure": False}
        try:
            fixed, place, unsure = resolve(row, answer)
        except ValueError as exc:
            reasons.append(str(exc))
            continue
        notes = ["사전에 없는 읽기여서 그 자리가 그 단어의 읽기로 읽히는지 확신하지 못한다"] if unsure else []
        return True, notes, {"reading": fixed, "form": place, "unsure": unsure}
    return False, list(dict.fromkeys(reasons)), None


@tool(
    {"word_id": int, "sentence": str, "reading": str},
    use="보기", about="쓴 예문에 그 단어가 그 읽기로 들었는지 검사한다. 넣지는 않는다",
)
def check_example(context: Context, word_id: int, sentence: str, reading: str) -> dict[str, Any]:
    """문장에 그 단어가 있고 읽기가 문장과, 그 자리가 그 단어의 읽기와 맞는가."""
    word = get_word(context.session, word_id)
    passes, reasons, _ = judge_example(word, sentence, reading)
    return {"passes": passes, "reasons": reasons}


# 쓰기 도구 (B만 쓴다). 내가 적은 값(표기, 읽기, 뜻)은 바꾸지 않는다. 바꾸는 길은 확인 목록의 "고침"뿐이다.

CARD_AGENT = {"card_agent"}
FIX_FIELDS = ("읽기", "뜻", "표기")
SET_TYPES = ("음독", "훈독", "특")
RELATION_KINDS = ("동의", "유의", "반의")


def card_kanji(context: Context) -> Kanji:
    char = (context.task.input or {}).get("kanji")
    kanji = context.session.scalar(select(Kanji).where(Kanji.char == char)) if char else None
    if kanji is None:
        raise Refused(f"이 작업의 카드가 단어장에 없다: {char}")
    return kanji


def card_links(context: Context, kanji: Kanji) -> list[WordKanji]:
    """그 카드에 적힌 단어의 연결. 카드의 순서대로다."""
    return list(context.session.scalars(
        select(WordKanji).where(WordKanji.kanji_id == kanji.id, WordKanji.card_order.is_not(None))
        .order_by(WordKanji.card_order, WordKanji.id)
    ))


def card_word(context: Context, word_id: int) -> Word:
    """이 작업의 카드에 든 단어. 아니면 거절한다."""
    word = get_word(context.session, word_id)
    if word_id not in {link.word_id for link in card_links(context, card_kanji(context))}:
        raise Refused(f"이 작업의 카드({context.task.input.get('kanji')})에 든 단어가 아니다: {word_id}")
    return word


@tool(
    {}, CARD_AGENT,
    use="보기", about="맡은 카드의 한자, 뜻, 적힌 단어를 꺼내 본다",
)
def read_card(context: Context) -> dict[str, Any]:
    """이 작업의 카드 한 장: 한자, 카드의 뜻, 카드에 적힌 단어.

    단어마다 id, 표기, 읽기, 뜻, 그 카드 한자의 읽기 종류, 읽기 종류를 아직 정하지 못한(`모름`) 한자를 준다.
    카드 한자의 읽기 종류는 카드의 칸으로 정해지므로, 정할 것은 대개 단어의 다른 한자다(説明의 説).
    """
    kanji = card_kanji(context)
    words = []
    for link in card_links(context, kanji):
        word = context.session.get(Word, link.word_id)
        unknown = context.session.scalars(
            select(Kanji.char).join(WordKanji, WordKanji.kanji_id == Kanji.id).where(
                WordKanji.word_id == word.id, WordKanji.reading_type == "모름", WordKanji.edited.is_(False),
            ).order_by(WordKanji.position)
        )
        words.append({
            "id": word.id, "surface": word.surface, "reading": word.reading,
            "glosses": glosses_of(context.session, word.id), "reading_type": link.reading_type,
            "unknown_kanji": list(dict.fromkeys(unknown)),
        })
    return {"kanji": kanji.char, "meaning": kanji.meaning, "words": words}


@tool(
    {"word_id": int, "field": str, "suggestion": (str, type(None)), "reason": str}, CARD_AGENT,
    use="쓰기", about="읽기, 뜻, 표기가 틀려 보이면 고칠 후보로 올린다. 값은 바꾸지 않고 사람이 확인에서 판정한다",
)
def propose_fix(context: Context, word_id: int, field: str, suggestion: str | None, reason: str) -> dict[str, Any]:
    """고칠 후보를 올린다. 값은 바꾸지 않는다. 넣기의 검사와 같은 중복 규칙(`review.suspect`)이다."""
    if field not in FIX_FIELDS:
        raise Refused(f"field는 {', '.join(FIX_FIELDS)} 가운데 하나다")
    if not reason.strip():
        raise Refused("reason이 비어 있다")
    word = card_word(context, word_id)
    fix = review.suspect(context.session, word, field, reason, found_by="에이전트", suggestion=suggestion)
    if fix is None:
        raise Refused("올리지 않았다. 내가 고친 단어이거나, 같은 칸에 같은 이유의 후보가 이미 있거나, 내가 맞다고 닫은 값이다")
    context.session.flush()
    return {"fix_id": fix.id}


@tool(
    {"word_id": int, "kanji": str, "type": str}, CARD_AGENT,
    use="쓰기", about="단어 속 한자를 음독, 훈독, 특 가운데 무엇으로 읽는지 정한다",
)
def set_reading_type(context: Context, word_id: int, kanji: str, type: str) -> dict[str, Any]:
    """코드가 정하지 못한(`모름`) 한자 연결의 읽기 종류를 정한다. 이미 정해진 것은 받지 않는다."""
    if type not in SET_TYPES:
        raise Refused(f"type은 {', '.join(SET_TYPES)} 가운데 하나다")
    card_word(context, word_id)
    links = list(context.session.scalars(
        select(WordKanji).join(Kanji).where(WordKanji.word_id == word_id, Kanji.char == kanji)
        .order_by(WordKanji.position)
    ))
    if not links:
        raise Refused(f"그 단어에 {kanji}의 연결이 없다")
    open_links = [link for link in links if link.reading_type == "모름" and not link.edited]
    if not open_links:
        raise Refused(f"{kanji}의 읽기 종류는 이미 정해진 것이다({links[0].reading_type})")
    for link in open_links:
        link.reading_type = type
    context.session.flush()
    return {"updated": len(open_links)}


@tool(
    {"word_a": int, "word_b": int, "kind": str, "note": str}, CARD_AGENT,
    use="쓰기", about="카드의 단어와 단어장의 단어를 동의, 유의, 반의로 잇는다",
)
def add_relation(context: Context, word_a: int, word_b: int, kind: str, note: str) -> dict[str, Any]:
    """관련 단어를 잇는다. `word_a`는 이 카드의 단어, `word_b`는 단어장의 아무 단어다."""
    if kind not in RELATION_KINDS:
        raise Refused(f"kind는 {', '.join(RELATION_KINDS)} 가운데 하나다")
    if word_a == word_b:
        raise Refused("같은 단어끼리는 잇지 않는다")
    card_word(context, word_a)
    get_word(context.session, word_b)
    a, b = sorted((word_a, word_b))
    if context.session.scalar(select(WordRelation.id).where(WordRelation.word_a_id == a, WordRelation.word_b_id == b)):
        raise Refused("이미 이어진 짝이다")
    relation = WordRelation(word_a_id=a, word_b_id=b, kind=kind, note=note.strip() or None, created_by="에이전트")
    context.session.add(relation)
    context.session.flush()
    return {"relation_id": relation.id}


@tool(
    {"word_id": int, "sentence": str, "reading": str, "korean": str, "unsure": bool}, CARD_AGENT,
    use="쓰기", about="예문(문장, 읽기, 한국어 뜻)을 넣는다",
)
def add_example(
    context: Context, word_id: int, sentence: str, reading: str, korean: str, unsure: bool,
) -> dict[str, Any]:
    """예문을 넣는다. `check_example`을 통과하고 한국어 뜻이 있어야 하며, 단어마다 셋까지다."""
    word = card_word(context, word_id)
    if is_expression(word):
        raise Refused("표현에는 에이전트가 예문을 쓰지 않는다")
    glosses = glosses_of(context.session, word.id)
    source_hash = word_hash(word.surface, word.reading, glosses)
    current, _ = standing(examples_of(context.session, [word.id]).get(word.id, []), source_hash)
    if len(current) >= EXAMPLES_PER_WORD:
        raise Refused(f"이 단어의 예문은 이미 셋이다(단어마다 {EXAMPLES_PER_WORD}개까지)")
    if sentence.strip() in {example.sentence for example in current}:
        raise Refused("이미 있는 예문과 같은 문장이다")
    korean = " ".join(korean.split())
    if not has_hangul(korean) or has_kana(korean):
        raise Refused("korean은 한글로 쓴 한국어 뜻이다")
    passes, reasons, fixed = judge_example(word, sentence, reading)
    if not passes:
        raise Refused("예문 검사에 어긋났다: " + " / ".join(reasons))
    example = Example(
        word_id=word.id, written_by="에이전트", sentence=sentence.strip(), reading=fixed["reading"], korean=korean,
        form=fixed["form"], unsure=unsure or fixed["unsure"], source_hash=source_hash,
    )
    context.session.add(example)
    context.session.flush()
    return {"example_id": example.id, "count": len(current) + 1}

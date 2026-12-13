from collections import defaultdict
from datetime import datetime
from itertools import batched, chain, islice
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session, object_session

from yomori import routes
from yomori.agent import card_agent_prompt, kanji_agent_prompt, word_agent_prompt
from yomori.config import get_settings
from yomori.db import utc_now
from yomori.importer.expressions import is_expression
from yomori.importer.readings import Reading, is_kanji
from yomori.importer.report import ImportReport
from yomori.importer.words import ImportedWord, WordKey, note_expression
from yomori.kanjidic.lookup import KanjiEntry
from yomori.models import Example, Kanji, KanjiReading, Run, Task, Word, WordGloss, WordKanji, make_gloss_key

ACTIVE_STATUSES = ("대기", "진행 중")
# 뒤에서 도는 종류. 다른 일이 다 끝난 뒤에 돌고, 단어를 "처리 중"으로 붙잡지도 실행 기록의 끝을 붙잡지도 않는다.
BACKGROUND_KINDS = (
    "example", "recheck_relations", "kanji_readings", "grammar_detail", "grammar_example", "check_grammar_example",
)
# 단어와 실행 기록을 붙잡는 작업. "남은 작업이 있는가"를 볼 때는 이것으로 본다.
HOLDING_TASKS = (Task.status.in_(ACTIVE_STATUSES), Task.kind.not_in(BACKGROUND_KINDS))
# 한 작업에 묶는 수. Hermes가 호출마다 늘 싣는 글(2.5k 토큰쯤)을 나눠 지게 하려는 것이다.
READING_TYPE_BATCH = 20
KANJI_MEANING_BATCH = 20
# check_words에 묶는 카드(어휘 노트, 메모)의 수. 23에서 같은 카드 스무 장을 1, 5, 10장씩 돌려 견주고 정했다.
CHECK_WORDS_BATCH = 5
# kanji_meaning에서 한자 하나에 딸려 보내는 단어의 수
MEANING_WORDS = 3
# v3: 방식 A의 check_words는 단어마다 lookup_word를 부른다. 도구 호출의 위(60번) 안에 들게 단어 수로도 자른다.
CHECK_WORDS_A_WORDS = 30
# v3 방식 B와 C의 에이전트. 쓰기 도구로 결과를 직접 올리고, 입력에 자기 작업의 번호(`task_id`)를 싣는다.
AGENT_KINDS = ("kanji_agent", "card_agent", "word_agent")


def close_finished_runs(session: Session, now: datetime | None = None) -> None:
    active = select(Task.id).where(Task.run_id == Run.id, *HOLDING_TASKS)
    runs = session.scalars(select(Run).where(
        Run.finished_at.is_(None), Run.report.is_not(None),
        Run.report["error"].as_string().is_(None), ~active.exists(),
    ))
    now = now or utc_now()
    for run in runs:
        run.finished_at = now


def card_word_ids(session: Session, kanji: Kanji) -> list[int]:
    """한자 카드에 적힌 단어의 id. 카드의 순서대로다. `card_agent`의 `read_card`가 보여 주는 단어와 같다."""
    return list(session.scalars(
        select(WordKanji.word_id).where(WordKanji.kanji_id == kanji.id, WordKanji.card_order.is_not(None))
        .order_by(WordKanji.card_order, WordKanji.id)
    ))


def task_key(task: Task) -> str | int | None:
    target = task.target or {}
    if task.kind == "merge_glosses":
        return next(iter(target.get("word", [])), None)
    return next(iter(target.get("kanji", [])), None)


def word_input(word: Word) -> dict[str, str]:
    return {"surface": word.surface, "reading": word.reading}


def check_words_input(items: list[ImportedWord]) -> list[dict[str, Any]]:
    result = []
    for item in items:
        candidate = item.match or next(iter(item.dictionary), None)
        english = list(islice(chain.from_iterable(candidate.glosses), 6)) if candidate else []
        row = {
            **word_input(item.word), "glosses": item.glosses,
            "in_dict": bool(item.dictionary), "dict_en": english,
        }
        expression = note_expression(item.sources) if item.sources else None
        if expression is not None:
            # 표현은 붙는 꼴과 예문도 보게 한다. 예문은 `일본어 / 한국어`의 꼴로, 노트에 적힌 순서다.
            row["pattern"] = expression.pattern or ""
            row["examples"] = [example_text(*example) for example in expression.examples]
        elif is_expression(item.word) and item.word.id is not None:
            # 화면에서 표현으로 넣은 단어를 어휘 노트나 카드에 적었다. 블록이 없으니 단어장의 붙는 꼴과 예문을 싣는다.
            # 그 고침은 노트에 줄이 없어 단어장만 고친다(`notefix.apply_block_field`).
            row["pattern"] = item.word.pattern or ""
            row["examples"] = stored_examples(item.word)
        result.append(row)
    return result


def stored_examples(word: Word) -> list[str]:
    """단어장에 있는 그 표현의 예문(노트나 화면에서 내가 적은 것). 적은 순서다."""
    session = object_session(word)
    if session is None:
        return []
    rows = session.execute(
        select(Example.sentence, Example.korean).where(Example.word_id == word.id, Example.note_order.is_not(None))
        .order_by(Example.note_order, Example.id)
    )
    return [example_text(sentence, korean) for sentence, korean in rows]


def example_text(sentence: str, korean: str) -> str:
    """노트의 예문 한 줄의 값. 고칠 후보의 그때의 값도 이 꼴이다."""
    return f"{sentence} / {korean}" if korean else sentence


def number_words(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{**row, "ref": ref} for ref, row in enumerate(rows, 1)]


# check_words의 카드. 단어의 줄은 `card`로 자기 카드를 가리킨다. 모양은 명세 "에이전트 지시문"에 있다.
CardKey = tuple[str, str]
CheckGroup = tuple[dict[str, Any], list[int], list[dict[str, Any]]]


def card_key(card: dict[str, Any]) -> CardKey:
    return ("kanji", card["kanji"]["char"]) if card.get("kanji") else ("note", card["note"])


def check_groups(task: Task) -> list[CheckGroup]:
    """check_words 작업을 카드마다 (카드, 단어의 id, 줄)로 푼다. 줄에서 `ref`와 `card`는 뺀다.

    23 전의 모양(카드 한 장, `kanji`나 `note`가 맨 위에 있다)도 카드 한 장으로 읽는다.
    """
    data, ids = task.input, (task.target or {}).get("word", [])
    if "cards" not in data:
        card = {"kanji": data.get("kanji")} if data.get("kanji") else {"kanji": None, "note": data.get("note")}
        cards, numbers = [card], [1] * len(data["words"])
    else:
        cards = [{key: value for key, value in card.items() if key != "card"} for card in data["cards"]]
        index = {card["card"]: at for at, card in enumerate(data["cards"])}
        numbers = [index[row["card"]] + 1 for row in data["words"]]
    groups: list[CheckGroup] = [(card, [], []) for card in cards]
    for word_id, row, number in zip(ids, data["words"], numbers):
        groups[number - 1][1].append(word_id)
        groups[number - 1][2].append({key: value for key, value in row.items() if key not in ("ref", "card")})
    return [group for group in groups if group[1]]


def pack_checks(groups: list[CheckGroup]) -> tuple[dict[str, Any], dict[str, list]]:
    """카드 여러 장을 check_words 작업 하나의 (입력, target)으로 묶는다."""
    cards = [{"card": number, **card} for number, (card, _, _) in enumerate(groups, 1)]
    rows = [{**row, "card": number} for number, (_, _, group) in enumerate(groups, 1) for row in group]
    target: dict[str, list] = {"word": [word_id for _, ids, _ in groups for word_id in ids]}
    chars = [card["kanji"]["char"] for card, _, _ in groups if card.get("kanji")]
    if chars:
        target["kanji"] = chars
    return {"cards": cards, "words": number_words(rows)}, target


def check_word_chunks(groups: list[CheckGroup], mode: str) -> list[list[CheckGroup]]:
    """check_words 작업 하나에 묶을 카드들. 카드 CHECK_WORDS_BATCH장까지다.

    v3: 방식 A는 단어 CHECK_WORDS_A_WORDS개까지로도 자른다. 한 카드가 그보다 많으면 그 카드만 한 작업이다.
    """
    if mode != "A":
        return [list(chunk) for chunk in batched(groups, CHECK_WORDS_BATCH)]
    chunks: list[list[CheckGroup]] = []
    words = 0
    for group in groups:
        size = len(group[1])
        if not chunks or len(chunks[-1]) == CHECK_WORDS_BATCH or words + size > CHECK_WORDS_A_WORDS:
            chunks.append([])
            words = 0
        chunks[-1].append(group)
        words += size
    return chunks


# v3: 방식 A에서 입력에서 빼는 키. 에이전트가 도구(lookup_word, find_related)로 찾는다.
A_DROPPED_WORD_KEYS = {"check_words": ("in_dict", "dict_en")}
A_DROPPED_CANDIDATE_KEYS = ("glosses",)


def mode_a_input(kind: str, task_input: dict[str, Any], target: dict[str, Any] | None) -> dict[str, Any]:
    """방식 A로 내줄 입력. 저장된 입력(v2 모양)은 바꾸지 않고 새 값을 돌려준다.

    - check_words: 줄의 사전 정보(`in_dict`, `dict_en`)를 뺀다.
    - relate: 후보의 뜻(`glosses`)을 빼고, 줄에 그 단어의 `id`를 더한다(find_related에 준다).
    - example: 줄에 그 단어의 `id`를 더한다(check_example에 준다).
    그 밖의 종류는 그대로 돌려준다. `id`는 `target["word"]`에서 `ref`의 차례로 온다.
    """
    if kind == "check_words":
        dropped = A_DROPPED_WORD_KEYS[kind]
        return {**task_input, "words": [
            {key: value for key, value in row.items() if key not in dropped} for row in task_input["words"]
        ]}
    if kind not in ("relate", "example"):
        return task_input
    ids = (target or {}).get("word", [])
    rows = []
    for word_id, row in zip(ids, task_input["words"]):
        shaped = {"ref": row["ref"], "id": word_id, **{key: value for key, value in row.items() if key != "ref"}}
        if kind == "relate":
            shaped["candidates"] = [
                {key: value for key, value in candidate.items() if key not in A_DROPPED_CANDIDATE_KEYS}
                for candidate in row["candidates"]
            ]
        rows.append(shaped)
    return {**task_input, "words": rows}


def prepare_check_words(session: Session, task: Task) -> None:
    """23 전에 올린 작업을 내줄 때 지금의 모양으로 바꾼다. 지시문이 지금의 모양을 말하기 때문이다."""
    if "cards" not in task.input:
        task.input, task.target = pack_checks(check_groups(task))


def reading_type_row(word: Word, readings: dict[str, list[Reading]]) -> dict[str, Any]:
    """reading_type의 입력에 드는 단어 하나. 화면 입력의 한자 연결 단계도 같은 모양으로 올린다."""
    return {
        **word_input(word),
        "kanji": [
            {"char": char,
             "on": [reading for kind, reading, _ in readings.get(char, []) if kind == "음"],
             "kun": [reading for kind, reading, _ in readings.get(char, []) if kind == "훈"]}
            for char in word.surface if is_kanji(char)
        ],
    }


def kanji_meaning_row(char: str, dictionary: dict[str, KanjiEntry], words: list[dict[str, Any]]) -> dict[str, Any]:
    """kanji_meaning의 입력에 드는 한자 하나."""
    return {"char": char, "korean": dictionary[char].korean if char in dictionary else [], "words": words}


def prune_words(task: Task, dropped: set[int]) -> bool:
    """대기 중인 작업(check_words, reading_type)에서 단어를 뺀다. 남은 것이 없으면 False다."""
    target = task.target or {}
    ids = target.get("word", [])
    if dropped.isdisjoint(ids):
        return True
    kept = [(word_id, row) for word_id, row in zip(ids, task.input["words"]) if word_id not in dropped]
    if not kept:
        return False
    task.target = {**target, "word": [word_id for word_id, _ in kept]}
    task.input = {**task.input, "words": number_words([row for _, row in kept])}
    if task.kind == "check_words" and "cards" in task.input:
        # 단어가 모두 빠진 카드는 뺀다.
        task.input, task.target = pack_checks(check_groups(task))
    return True


def prune_kanji(task: Task, dropped: set[str]) -> bool:
    """대기 중인 kanji_meaning에서 한자를 뺀다. 남은 것이 없으면 False다."""
    kept = [row for row in task.input["kanji"] if row["char"] not in dropped]
    if len(kept) == len(task.input["kanji"]):
        return True
    if not kept:
        return False
    task.target = {"kanji": [row["char"] for row in kept]}
    task.input = {**task.input, "kanji": kept}
    return True


def kanji_agent_targets(session: Session, kanji: dict[str, Kanji], chars: list[str]) -> list[tuple[str, list[str]]]:
    """v3 방식 C의 한자 에이전트가 맡을 (한자, 채울 것). 채울 것은 `뜻`, `음훈` 가운데 빈 것이다.

    - 뜻: 비어 있고 내가 고치지 않은 한자.
    - 음훈: 하나도 없는 임시 한자(v2의 `kanji_readings`와 같은 범위다. 카드가 있는 한자의 음훈은 카드가 정본이다).
      상용한자는 상용한자표에서 코드가 바로 채우고(v2와 같다. 표가 정본이라 에이전트가 고를 것이 없다),
      표에 없는 한자만 에이전트가 한자 사전의 후보에서 고른다. 후보가 없는 한자와, 설정(`provisional_readings`)을
      끈 동안은 음훈을 묻지 않는다. 음훈을 이미 물은 적이 있는 한자(고를 것이 없다고 답한 한자)도 다시 묻지 않는다.
    - 뜻이나 음훈을 이미 묻고 있는(대기, 진행 중) 작업이 있는 한자는 다시 올리지 않는다.
    """
    # 불러오는 차례 때문에 여기서 가져온다(`importer/kanji_readings`는 사전과 설정을 읽는다).
    from yomori.importer.kanji_readings import (
        asked_kanji, candidates, fill_from_table, jouyou_table, load_dictionary,
    )

    session.flush()
    rows = [kanji[char] for char in dict.fromkeys(chars)]
    asking = {
        char for task in session.scalars(select(Task).where(
            Task.kind.in_(("kanji_agent", "kanji_meaning", "kanji_readings")), Task.status.in_(ACTIVE_STATUSES),
        )) if task not in session.deleted for char in (task.target or {}).get("kanji", [])
    }
    rows = [row for row in rows if row.char not in asking]
    if not rows:
        return []
    bare: list[Kanji] = []
    if get_settings().provisional_readings:
        has_readings = set(session.scalars(
            select(KanjiReading.kanji_id).where(KanjiReading.kanji_id.in_([row.id for row in rows])).distinct()
        ))
        asked = asked_kanji(session) | {
            task.input.get("kanji") for task in session.scalars(
                select(Task).where(Task.kind == "kanji_agent", Task.status == "끝남")
            ) if kanji_agent_prompt.READINGS in (task.input or {}).get("fill", [])
        }
        bare = [
            row for row in rows if row.status == "임시" and row.id not in has_readings and row.char not in asked
        ]
        table = jouyou_table() if bare else None
        if table is not None:
            bare = fill_from_table(session, bare, table)
    dictionary = (load_dictionary([row.char for row in bare]) or {}) if bare else {}
    choosable = {row.char for row in bare if row.char in dictionary and any(candidates(dictionary[row.char]))}
    targets = []
    for row in rows:
        fill = []
        if not row.edited and not (row.meaning or "").strip():
            fill.append(kanji_agent_prompt.MEANING)
        if row.char in choosable:
            fill.append(kanji_agent_prompt.READINGS)
        if fill:
            targets.append((row.char, fill))
    return targets


def meaning_words(
    session: Session, words: dict[WordKey, Word], changed: list[ImportedWord],
    provisional: list[str],
) -> dict[str, list[dict[str, Any]]]:
    result: dict[str, list[dict[str, Any]]] = {char: [] for char in provisional}
    saved = {item.word.id: item.glosses for item in changed}
    for (surface, _), word in words.items():
        for char in dict.fromkeys(surface):
            if char not in result or len(result[char]) == MEANING_WORDS:
                continue
            if word.id not in saved:
                saved[word.id] = list(session.scalars(
                    select(WordGloss.gloss).where(WordGloss.word_id == word.id)
                    .order_by(WordGloss.position, WordGloss.id)
                ))
            result[char].append({**word_input(word), "glosses": saved[word.id]})
    return result


def enqueue_tasks(
    session: Session, run: Run, words: dict[WordKey, Word], changed: list[ImportedWord],
    unknown: list[ImportedWord], reading_changed: set[int], kanji: dict[str, Kanji],
    readings: dict[str, list[Reading]], dictionary: dict[str, KanjiEntry], report: ImportReport,
    blank: list[str] | None = None,
) -> None:
    """`blank`는 카드가 있어도 뜻이 빈 한자다. 단어에서 생긴 한자(`provisional_kanji`)와 함께 `kanji_meaning`에 올린다."""
    pending: dict[tuple[str, str | int | None], list[Task]] = defaultdict(list)
    changed_ids = {item.word.id for item in changed}
    removed_words: set[int] = set()
    queued_words: set[int] = set()
    deleted = False

    def remove(task: Task) -> None:
        nonlocal deleted
        session.delete(task)
        deleted = True
        removed_words.update((task.target or {}).get("word", []))

    def cancel(kind: str, key: str | int) -> list[Task]:
        tasks = pending.pop((kind, key), [])
        for task in tasks:
            remove(task)
        return tasks

    def queue(kind: str, payload: dict[str, Any], target: dict[str, list], **extra: Any) -> Task:
        task = Task(
            kind=kind, input=payload, target=target, status="대기", origin="넣기", run=run, mode=run.mode, **extra,
        )
        session.add(task)
        report.tasks[kind] = report.tasks.get(kind, 0) + 1
        queued_words.update(target.get("word", []))
        return task

    # 대기 중인 check_words에 든 카드. 그 카드에 새로 묻는 단어가 있으면 그 카드만 꺼내 새 줄과 잇는다.
    checking: dict[CardKey, list[Task]] = defaultdict(list)

    # 대기 중인 작업을 지금의 노트에 맞춘다. 묶음에서는 해당하는 단어나 한자만 뺀다.
    settled: set[int] = set()
    if reading_changed:
        unresolved = set(session.scalars(select(WordKanji.word_id).where(
            WordKanji.word_id.in_(reading_changed), WordKanji.reading_type == "모름",
        )))
        settled = reading_changed - unresolved
    reading_dropped = settled | {item.word.id for item in unknown}
    meaning_chars = list(dict.fromkeys([*report.provisional_kanji, *(blank or [])]))
    kanji_dropped = {*report.promoted_kanji, *meaning_chars}

    # 화면 입력이 올린 작업은 건드리지 않는다. 지우면 그 단어의 단계가 넘어가지 못한다.
    for task in session.scalars(select(Task).where(
        Task.status == "대기", Task.kind.in_(report.tasks), Task.origin == "넣기",
    ).order_by(Task.id)):
        before = set((task.target or {}).get("word", []))
        if task.kind == "check_words":
            kept = prune_words(task, changed_ids)
        elif task.kind == "reading_type":
            kept = prune_words(task, reading_dropped)
        elif task.kind == "kanji_meaning":
            kept = prune_kanji(task, kanji_dropped)
        else:
            kept = True
        if not kept:
            remove(task)
            continue
        if task.kind == "reading_type":
            removed_words.update(before - set(task.target["word"]))
        if task.kind == "check_words":
            for card, _, _ in check_groups(task):
                checking[card_key(card)].append(task)
            continue
        pending[task.kind, task_key(task)].append(task)

    for word_id in changed_ids:
        cancel("merge_glosses", word_id)

    by_source: dict[str, list[ImportedWord]] = defaultdict(list)
    for item in changed:
        by_source[next(iter(item.sources))].append(item)

    # 새로 묻는 카드. 같은 카드가 대기 중인 작업에 있으면 그 작업에서 그 카드만 꺼내 앞의 줄로 잇는다.
    # 함께 묶였던 다른 카드는 그 작업에 남는다. 카드가 모두 빠진 작업은 지운다.
    groups: dict[CardKey, CheckGroup] = {}
    # 묶음(카드, 노트)마다 맡는 에이전트. 방식과 그 묶음의 종류로 표(`yomori/routes.py`)에서 읽는다.
    agents: dict[CardKey, tuple[str, ...]] = {}
    # 한자 에이전트가 맡는 묶음의 단어에 든 한자
    agent_chars: list[str] = []
    for name, items in by_source.items():
        source = items[0].sources[name]
        # 어휘 노트는 파일 이름(`시간`), 표현 노트는 폴더까지 붙인 이름(`표현/문형`)으로 카드를 가른다.
        note = source.name if source.expression else source.filename
        card = {"kanji": {"char": name, "meaning": kanji[name].meaning}} if source.card \
            else {"kanji": None, "note": note}
        key = card_key(card)
        ids, rows = [item.word.id for item in items], check_words_input(items)
        older_ids: list[int] = []
        older_rows: list[dict[str, Any]] = []
        for task in sorted(checking.get(key, []), key=lambda task: task.id):
            kept = []
            for older, older_group_ids, older_group_rows in check_groups(task):
                if card_key(older) == key:
                    older_ids += older_group_ids
                    older_rows += older_group_rows
                else:
                    kept.append((older, older_group_ids, older_group_rows))
            if kept:
                task.input, task.target = pack_checks(kept)
            else:
                remove(task)
        groups[key] = (card, older_ids + ids, older_rows + rows)
        agents[key] = routes.agents_for(run.mode, source.format)
        if routes.KANJI_AGENT in agents[key]:
            agent_chars += [char for item in items for char in item.word.surface if is_kanji(char) and char in kanji]
    # v3: 어느 에이전트가 맡는지는 방식과 항목의 종류로 정해진 표(`yomori/routes.py`)를 따른다.
    # B(카드 에이전트)의 한자 카드는 카드마다 `card_agent` 하나가, C(단어 에이전트)의 어휘 노트와 표현 노트의 단어는
    # 묶음마다 `word_agent` 하나가 검사, 읽기 종류, 관련어, 예문을 맡는다. 에이전트가 맡은 단어에는 check_words와
    # reading_type을 올리지 않는다. 표에 없는 항목(B의 어휘와 표현, C의 한자 카드)은 형식이 섞인 넣기에만 있다.
    # v2의 작업으로 간다(관련어와 예문은 `importer/run.py`가 올린다).
    agent_words: set[int] = set()
    # 대기 중인 `word_agent` 묶음에 든 단어를 이번에 다시 묻는다. 그 묶음에서 뺀다. 이번 넣기가 C면 새 묶음이나 카드의
    # 에이전트가, 아니면 그 방식의 작업이 그 단어를 맡는다. 두 쪽이 같은 단어를 함께 보지 않게 방식을 가리지 않고 뺀다.
    asked_again = {word_id for _, ids, _ in groups.values() for word_id in ids}
    for task in session.scalars(select(Task).where(
        Task.kind == "word_agent", Task.status == "대기", Task.origin == "넣기",
    ).order_by(Task.id)):
        kept = [word_id for word_id in (task.target or {}).get("word", []) if word_id not in asked_again]
        if not kept:
            remove(task)
        elif len(kept) != len(task.target["word"]):
            task.target = {**task.target, "word": kept}
    if agent_chars:
        # C(단어 에이전트): 어휘와 표현의 단어에 든 한자 가운데 뜻이나 음훈이 빈 것은 한자마다 `kanji_agent` 하나가
        # 도구로 채운다. 그 한자에는 `kanji_meaning`을 올리지 않는다.
        # 단어를 보는 에이전트보다 먼저 돈다(`agent/queue.py`). 작업 목록에서도 앞에 오게 먼저 올린다.
        mine = set(agent_chars)
        for char, fill in kanji_agent_targets(
            session, kanji, [*(char for char in meaning_chars if char in mine), *agent_chars],
        ):
            queue("kanji_agent", {"kanji": char, "fill": fill}, {"kanji": [char]},
                  prompt_version=kanji_agent_prompt.VERSION)
        meaning_chars = [char for char in meaning_chars if char not in mine]
    cards = {key: group for key, group in groups.items() if routes.CARD_AGENT in agents[key]}
    note_groups = {key: group for key, group in groups.items() if routes.WORD_AGENT in agents[key]}
    groups = {key: group for key, group in groups.items() if key not in cards and key not in note_groups}
    if cards:
        for key in cards:
            # 대기 중인 같은 카드의 작업은 이번 것으로 바꾼다. 에이전트는 카드를 그때의 단어장에서 읽는다.
            for task in session.scalars(select(Task).where(
                Task.kind == "card_agent", Task.status == "대기", Task.origin == "넣기",
            ).order_by(Task.id)):
                if task.input.get("kanji") == key[1]:
                    remove(task)
            ids = card_word_ids(session, kanji[key[1]])
            agent_words.update(ids)
            # 대기 중이던 check_words에서 꺼낸 단어 가운데 이제 카드에 없는 것은 어느 작업에도 들지 않는다.
            removed_words.update(set(cards[key][1]) - set(ids))
            queue("card_agent", {"kanji": key[1]}, {"word": ids, "kanji": [key[1]]},
                  prompt_version=card_agent_prompt.VERSION)
    if note_groups:
        size = get_settings().word_agent_batch
        for card, ids, _ in note_groups.values():
            agent_words.update(ids)
            for chunk in batched(ids, size):
                queue("word_agent", {"note": card["note"]}, {"word": list(chunk)},
                      prompt_version=word_agent_prompt.VERSION)

    for chunk in check_word_chunks(list(groups.values()), run.mode or "v2"):
        queue("check_words", *pack_checks(chunk))

    for items in batched([item for item in unknown if item.word.id not in agent_words], READING_TYPE_BATCH):
        rows = [reading_type_row(item.word, readings) for item in items]
        queue("reading_type", {"words": number_words(rows)}, {"word": [item.word.id for item in items]})

    for item in changed:
        word = item.word
        glosses = {source.name: source.glosses for source in item.sources.values()}
        glosses = {name: values for name, values in glosses.items() if values}
        keys = {frozenset(map(make_gloss_key, values)) for values in glosses.values()}
        if len(keys) > 1:
            payload = {"word": word_input(word), "sources": [
                {"card": name, "glosses": values} for name, values in glosses.items()
            ]}
            queue("merge_glosses", payload, {"word": [word.id]})

    if run.mode in routes.AGENT_ROUTE_MODES:
        session.flush()
        for task in session.scalars(select(Task).where(Task.kind.in_(AGENT_KINDS), Task.run_id == run.id)):
            if "task_id" not in task.input:
                task.input = {"task_id": task.id, **task.input}

    # 받아 갔거나 화면 입력이 올린 뜻 작업이 이미 묻고 있는 한자는 다시 올리지 않는다. 답은 빈칸만 채운다.
    asking = {
        char for task in session.scalars(select(Task).where(
            Task.kind == "kanji_meaning", Task.status.in_(ACTIVE_STATUSES),
        )) if task not in session.deleted for char in (task.target or {}).get("kanji", [])
    }
    meaning_chars = [char for char in meaning_chars if char in report.provisional_kanji or char not in asking]
    if meaning_chars:
        examples = meaning_words(session, words, changed, meaning_chars)
        for chars in batched(meaning_chars, KANJI_MEANING_BATCH):
            rows = [kanji_meaning_row(char, dictionary, examples[char]) for char in chars]
            queue("kanji_meaning", {"kanji": rows}, {"kanji": list(chars)})

    for item in changed:
        item.word.agent_done = item.word.id not in queued_words
    if agent_words:
        # 카드의 에이전트는 바뀌지 않은 단어도 본다. 끝날 때까지 처리 중이다.
        for word in session.scalars(select(Word).where(Word.id.in_(agent_words))):
            word.agent_done = False

    affected = removed_words - changed_ids - queued_words
    if affected:
        for target in session.scalars(select(Task.target).where(*HOLDING_TASKS)):
            affected.difference_update((target or {}).get("word", []))
        for word in session.scalars(select(Word).where(Word.id.in_(affected))):
            word.agent_done = True

    if deleted:
        close_finished_runs(session)

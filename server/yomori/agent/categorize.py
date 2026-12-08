"""카테고리 부여 `categorize`의 모양 검사와 결과 넣기. 지시문은 `categorize_prompt.py`에 있다.

입력과 출력의 모양은 `specs/agent-prompts.md`에 있다.
`kinds.py`가 이 파일을 불러오면 `HANDLERS`에 스스로 등록한다.
"""
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from yomori.agent.kinds import HANDLERS, Handler, expect, expect_keys, expect_list, is_ref, is_text, target_words
from yomori.importer.categorize import refresh_lists
from yomori.models import Category, SuggestedCategory, Task, Word, WordCategory

# 에이전트가 한 단어에 붙일 수 있는 수
MAX_CATEGORIES = 3
# 새 이름의 추천을 받는 선. 단어 하나만을 위한 추천은 받지 않는다. 이미 기다리는 이름에는 하나여도 근거를 더한다.
NEW_SUGGESTION_WORDS = 2
# 카테고리 목록에 보이는 선. 근거가 된 단어가 이보다 적은 추천은 쌓아 두기만 한다.
SUGGESTION_SHOWN_FROM = 3


def example_count(suggestion: SuggestedCategory) -> int:
    """근거가 된 단어의 수. 같은 단어는 한 번만 센다."""
    return len({example["word"] for example in suggestion.examples})


def clean_name(name: str) -> str:
    return " ".join(name.split())


def check(task: Task, output: Any) -> None:
    expect_keys(output, {"assign", "suggest"}, "출력")
    expect_list(output["assign"], "assign")
    expect_list(output["suggest"], "suggest")
    count = len(task.input["words"])
    seen = set()
    for index, answer in enumerate(output["assign"], 1):
        where = f"assign의 {index}번째"
        expect_keys(answer, {"ref", "categories"}, where)
        expect(is_ref(answer["ref"], count), f"{where}: ref가 입력에 없다")
        expect(answer["ref"] not in seen, f"{where}: ref {answer['ref']}이 두 번 나온다")
        seen.add(answer["ref"])
        expect_list(answer["categories"], f"{where}의 categories")
        expect(all(is_text(name) for name in answer["categories"]), f"{where}: categories에 글이 아닌 것이 있다")
    expect(len(seen) == count, "assign: 입력의 단어가 모두 있지 않다")
    for index, suggestion in enumerate(output["suggest"], 1):
        where = f"suggest의 {index}번째"
        expect_keys(suggestion, {"name", "refs"}, where)
        expect(is_text(suggestion["name"]) and suggestion["name"].strip() != "", f"{where}: name이 비어 있다")
        expect_list(suggestion["refs"], f"{where}의 refs")
        expect(all(is_ref(ref, count) for ref in suggestion["refs"]), f"{where}: refs에 입력에 없는 ref가 있다")


def add_examples(suggestion: SuggestedCategory, words: list[Word]) -> None:
    """추천의 근거에 단어를 더한다. 이미 든 단어는 다시 넣지 않는다."""
    known = {example["word"] for example in suggestion.examples}
    added = [{"word": word.id, "surface": word.surface} for word in words if word.id not in known]
    if added:
        # JSON인 필드는 새 값을 통째로 넣어야 저장된다.
        suggestion.examples = [*suggestion.examples, *added]


def apply(session: Session, task: Task, output: Any) -> None:
    words = target_words(session, task)
    categories = {row.name: row for row in session.scalars(select(Category))}
    # 단어마다 에이전트가 붙이려는 카테고리. 목록에 없는 이름은 버리고 셋까지만 받는다.
    wanted: dict[int, dict[int, Category]] = {}
    for answer in output["assign"]:
        word = words[answer["ref"] - 1]
        if word is None:
            continue
        names = dict.fromkeys(name for name in answer["categories"] if name in categories)
        wanted[word.id] = {categories[name].id: categories[name] for name in list(names)[:MAX_CATEGORIES]}
    listed = set(task.input["categories"])

    suggestions = {row.name: row for row in session.scalars(select(SuggestedCategory))}
    for item in output["suggest"]:
        name = clean_name(item["name"])
        based_on = [word for ref in dict.fromkeys(item["refs"]) if (word := words[ref - 1]) is not None]
        if not based_on:
            continue
        if name in categories:
            # 작업을 올린 뒤에 생긴 카테고리다(같은 이름의 추천을 그 사이에 추가했다). 추천으로 쌓지 않고 붙인다.
            # 입력의 목록에 있던 이름을 추천에 적은 것은 버린다. 붙일 것이면 assign에 적었어야 한다.
            for word in based_on if name not in listed else ():
                chosen = wanted.setdefault(word.id, {})
                if len(chosen) < MAX_CATEGORIES:
                    chosen[categories[name].id] = categories[name]
        elif name not in suggestions:
            # 단어 하나만을 위한 새 추천은 받지 않는다.
            if len(based_on) < NEW_SUGGESTION_WORDS:
                continue
            suggestions[name] = row = SuggestedCategory(name=name, examples=[], status="대기")
            add_examples(row, based_on)
            session.add(row)
        elif suggestions[name].status == "대기":
            add_examples(suggestions[name], based_on)
        # 버린 이름은 다시 받지 않는다.

    # 기다리는 추천의 이름을 assign에 적는 일이 있다. 목록에 없어 붙이지는 못하고, 그 추천의 근거로 센다.
    # 이 답이 새로 추천한 이름도 같다. 그래서 suggest를 넣은 뒤에 센다.
    for answer in output["assign"]:
        word = words[answer["ref"] - 1]
        for name in dict.fromkeys(clean_name(name) for name in answer["categories"]) if word is not None else ():
            waiting = suggestions.get(name)
            if name not in categories and waiting is not None and waiting.status == "대기":
                add_examples(waiting, [word])

    if not wanted:
        return
    by_word: dict[int, dict[int, WordCategory]] = {word_id: {} for word_id in wanted}
    for link in session.scalars(select(WordCategory).where(WordCategory.word_id.in_(wanted))):
        by_word[link.word_id][link.category_id] = link
    for word_id, chosen in wanted.items():
        links = by_word[word_id]
        for category_id, link in links.items():
            # 전에 에이전트가 붙인 것은 이번 답으로 바꾼다. 내가 붙이거나 고친 것은 그대로 둔다.
            if category_id not in chosen and link.assigned_by == "에이전트" and not link.edited:
                session.delete(link)
        session.add_all(
            WordCategory(word_id=word_id, category=category, assigned_by="에이전트")
            for category_id, category in chosen.items() if category_id not in links
        )


HANDLERS["categorize"] = Handler(check, apply, refresh_lists)

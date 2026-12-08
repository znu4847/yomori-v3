"""관계 지도의 점과 선. `specs/screens/relation-map.md`와 `specs/api.md`의 "관계 지도".

화면은 받은 점과 선을 놓기만 한다. 무엇을 보일지, 넘칠 때 무엇을 남길지는 여기서 정한다.
"""
import re
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from yomori.api.browse import DatabaseSession, KATAKANA_TO_HIRAGANA, _error, _find_kanji, _find_word, kanji_order
from yomori.api.shapes import word_glosses
from yomori.config import get_settings
from yomori.jmdict.lookup import open_dictionary
from yomori.kanjirel.lookup import has_relations, similar_chars
from yomori.models import Category, Kanji, KanjiReading, Word, WordCategory, WordKanji, WordRelation

router = APIRouter(prefix="/api")

# 한 번에 보이는 점. 가운데도 하나로 센다.
NODE_LIMIT = 60
# 카테고리 관점에서 가운데의 카테고리 곁에 보이는 이웃 카테고리.
NEIGHBOR_LIMIT = 4
# 이웃 카테고리마다 자리를 남겨 두는 단어의 수.
NEIGHBOR_WORDS = 3
# 가운데가 카테고리 관점의 한자일 때, 그 한자의 단어가 든 카테고리.
FOCUS_CATEGORY_LIMIT = 5

@dataclass
class MapNode:
    id: str
    kind: str
    key: str | int
    label: str
    ring: int
    focus: bool = False
    reading: str | None = None
    gloss: str | None = None
    status: str | None = None
    count: int | None = None
    # 표기가 같은 단어를 한 점으로 합쳤을 때 그 단어들의 id.
    ids: list[int] = field(default_factory=list)

    def shape(self) -> dict:
        shape = {
            "id": self.id, "kind": self.kind, "key": self.key, "label": self.label, "ring": self.ring,
            "focus": self.focus,
        }
        if self.kind == "kanji":
            shape |= {"gloss": self.gloss, "status": self.status}
        elif self.kind == "word":
            shape |= {"reading": self.reading, "gloss": self.gloss, "ids": self.ids}
        else:
            shape |= {"count": self.count}
        return shape


class Graph:
    """넣은 차례가 남길 차례다. 점이 상한에 닿으면 그 뒤의 것은 세기만 한다."""

    def __init__(self) -> None:
        self.nodes: dict[str, MapNode] = {}
        self.edges: dict[tuple[str, str, str], None] = {}
        self.hidden: set[str] = set()

    def add(self, node: MapNode, limit: int = NODE_LIMIT) -> bool:
        """limit은 이 점을 넣을 때까지 채워도 되는 수다. 뒤에 넣을 것의 자리를 남겨 둘 때 낮춘다."""
        if node.id in self.nodes:
            return True
        if len(self.nodes) >= min(limit, NODE_LIMIT):
            self.hidden.add(node.id)
            return False
        self.nodes[node.id] = node
        return True

    def link(self, a: str, b: str, kind: str) -> None:
        if a == b:
            return
        if (b, a, kind) in self.edges:
            return
        self.edges[(a, b, kind)] = None

    def shape(self, view: str, center: str) -> dict:
        edges = [
            {"a": a, "b": b, "kind": kind} for a, b, kind in self.edges
            if a in self.nodes and b in self.nodes
        ]
        return {
            "view": view, "center": center,
            "nodes": [node.shape() for node in self.nodes.values()],
            "edges": edges,
            "hidden": len(self.hidden - self.nodes.keys()),
        }


def kanji_id(char: str) -> str:
    return "k:" + char


def word_id(word_id: int) -> str:
    return f"w:{word_id}"


def category_id(category_id: int) -> str:
    return f"c:{category_id}"


def _kanji_node(kanji: Kanji, ring: int, focus: bool = False) -> MapNode:
    return MapNode(
        kanji_id(kanji.char), "kanji", kanji.char, kanji.char, ring, focus,
        gloss=kanji.meaning or None, status=kanji.status,
    )


def _reading_key(word: Word) -> str:
    return word.reading.translate(KATAKANA_TO_HIRAGANA)


class Words:
    """단어의 점을 만든다. 표기가 같은 단어는 한 점이다(한자 관점). 뜻은 첫 뜻 하나다."""

    def __init__(self, session: Session, merge: bool) -> None:
        self.session = session
        self.merge = merge
        self.point: dict[int, str] = {}

    def nodes(self, words: Iterable[Word], ring: int, focus_ids: set[int] = frozenset()) -> list[MapNode]:
        words = list(words)
        if self.merge:
            # 같은 표기의 다른 읽기도 한 점에 모은다. 먼저 나온 단어가 그 점의 첫째다.
            firsts: dict[str, Word] = {}
            for word in words:
                firsts.setdefault(word.surface, word)
            others = self.session.scalars(
                select(Word).where(Word.surface.in_(list(firsts)), Word.id.not_in([word.id for word in firsts.values()]))
                .order_by(Word.id)
            ).all() if firsts else []
            groups = {surface: [first] for surface, first in firsts.items()}
            for word in others:
                groups[word.surface].append(word)
            grouped = list(groups.values())
        else:
            grouped = [[word] for word in words]
        glosses = word_glosses(self.session, [group[0].id for group in grouped])
        result = []
        for group in grouped:
            first = group[0]
            readings = list(dict.fromkeys(word.reading for word in group))
            node = MapNode(
                word_id(first.id), "word", first.id, first.surface, ring,
                focus=any(word.id in focus_ids for word in group),
                reading="・".join(readings) if first.reading != first.surface else None,
                gloss=next((gloss.gloss for gloss in glosses.get(first.id, ())), None),
                ids=[word.id for word in group],
            )
            for word in group:
                self.point.setdefault(word.id, node.id)
            result.append(node)
        return result


def _word_order(row) -> tuple:
    word, card_order = row
    return (card_order is None, card_order or 0, _reading_key(word), word.id)


def _words_of_kanji(session: Session, kanji_ids: Iterable[int]) -> dict[int, list[Word]]:
    """한자마다 그 한자를 쓰는 단어. 카드에 적힌 순서가 먼저이고, 그 뒤는 읽기의 가나 순이다."""
    kanji_ids = list(kanji_ids)
    rows = session.execute(
        select(WordKanji.kanji_id, Word, WordKanji.card_order).join(Word)
        .where(WordKanji.kanji_id.in_(kanji_ids))
    ).all() if kanji_ids else []
    by_kanji: dict[int, list] = defaultdict(list)
    for kanji_id_, word, card_order in rows:
        by_kanji[kanji_id_].append((word, card_order))
    result = {}
    for key, items in by_kanji.items():
        seen: dict[int, Word] = {}
        for word, _ in sorted(items, key=_word_order):
            seen.setdefault(word.id, word)
        result[key] = list(seen.values())
    return result


def _kanji_of_words(session: Session, word_ids: Iterable[int]) -> dict[int, list[Kanji]]:
    word_ids = list(word_ids)
    rows = session.execute(
        select(WordKanji.word_id, Kanji).join(Kanji).where(WordKanji.word_id.in_(word_ids))
        .order_by(WordKanji.word_id, WordKanji.position)
    ).all() if word_ids else []
    result: dict[int, list[Kanji]] = defaultdict(list)
    for word_id_, kanji in rows:
        if kanji not in result[word_id_]:
            result[word_id_].append(kanji)
    return result


def _relations(session: Session, word_ids: Iterable[int]) -> list[WordRelation]:
    word_ids = list(word_ids)
    if not word_ids:
        return []
    return session.scalars(
        select(WordRelation).where(or_(WordRelation.word_a_id.in_(word_ids), WordRelation.word_b_id.in_(word_ids)))
        .order_by(WordRelation.id)
    ).all()


def _link_relations(session: Session, graph: Graph, words: Words) -> None:
    """보이는 단어끼리의 동의, 유의, 반의를 잇는다."""
    for relation in _relations(session, words.point):
        a, b = words.point.get(relation.word_a_id), words.point.get(relation.word_b_id)
        if a and b:
            graph.link(a, b, relation.kind)


def _same_on(session: Session, kanji: Kanji) -> list[Kanji]:
    on = select(KanjiReading.reading).where(KanjiReading.kanji_id == kanji.id, KanjiReading.kind == "음")
    return session.scalars(
        select(Kanji).join(KanjiReading).where(
            Kanji.id != kanji.id, KanjiReading.kind == "음", KanjiReading.reading.in_(on),
        ).distinct().order_by(*kanji_order)
    ).all()


def _similar(session: Session, kanji: Kanji) -> list[Kanji]:
    path = get_settings().dictionary_path
    if not path.is_file():
        return []
    with open_dictionary(path) as connection:
        if not has_relations(connection):
            return []
        chars = similar_chars(kanji.char, connection)
    found = {item.char: item for item in session.scalars(select(Kanji).where(Kanji.char.in_(chars)))}
    return [found[char] for char in chars if char in found]


def _kanji_view_of_kanji(session: Session, kanji: Kanji) -> dict:
    graph = Graph()
    words = Words(session, merge=True)
    center = _kanji_node(kanji, 0, focus=True)
    graph.add(center)

    ring_words = _words_of_kanji(session, [kanji.id]).get(kanji.id, [])
    ring = words.nodes(ring_words, 1)
    for node in ring:
        if graph.add(node):
            graph.link(center.id, node.id, "kanji_word")

    # 가운데와 바로 이어진 한자(음독이 같은 한자, 형태가 비슷한 한자)가 단어를 거쳐 이어진 한자보다 가깝다.
    for kind, others in (("same_on", _same_on(session, kanji)), ("similar", _similar(session, kanji))):
        for other in others:
            if graph.add(_kanji_node(other, 2)):
                graph.link(center.id, kanji_id(other.char), kind)

    # 넘쳐서 보이지 않는 단어의 한자도 센다. "더 있다"의 수에 든다.
    kanji_of = _kanji_of_words(session, [word.id for word in ring_words])
    users: dict[str, list[str]] = defaultdict(list)
    found: dict[str, Kanji] = {}
    for word in ring_words:
        for other in kanji_of.get(word.id, []):
            if other.id != kanji.id:
                found[other.char] = other
                point = words.point[word.id]
                if point not in users[other.char]:
                    users[other.char].append(point)
    # 여러 단어가 함께 쓰는 한자가 먼저다.
    order = sorted(found, key=lambda char: (-len(users[char]), list(found).index(char)))
    for char in order:
        if graph.add(_kanji_node(found[char], 2)):
            for user in users[char]:
                graph.link(user, kanji_id(char), "kanji_word")

    _link_relations(session, graph, words)
    return graph.shape("kanji", center.id)


def _kanji_view_of_word(session: Session, word: Word) -> dict:
    graph = Graph()
    words = Words(session, merge=True)
    center = words.nodes([word], 0, focus_ids={word.id})[0]
    graph.add(center)

    own = _kanji_of_words(session, [word.id]).get(word.id, [])
    for kanji in own:
        if graph.add(_kanji_node(kanji, 1)):
            graph.link(center.id, kanji_id(kanji.char), "kanji_word")

    related = _relations(session, [word.id])
    others = {item.id: item for item in session.scalars(select(Word).where(Word.id.in_(
        [relation.word_b_id if relation.word_a_id == word.id else relation.word_a_id for relation in related]
    )))}
    related_words = list({
        (relation.word_b_id if relation.word_a_id == word.id else relation.word_a_id): None for relation in related
    })
    for node in words.nodes([others[key] for key in related_words if words.point.get(key) is None], 1):
        graph.add(node)

    # 둘째 고리: 구성 한자마다 그 한자를 쓰는 다른 단어. 한자마다 남은 자리를 고르게 나눈다.
    by_kanji = _words_of_kanji(session, [kanji.id for kanji in own])
    lists = [
        [other for other in by_kanji.get(kanji.id, []) if other.surface != word.surface] for kanji in own
    ]
    # 가운데와 첫 고리에 이미 있는 표기는 다시 넣지 않는다.
    seen: set[str] = {word.surface, *(others[key].surface for key in related_words)}
    queues = [[] for _ in own]
    for index, items in enumerate(lists):
        for other in items:
            if other.surface not in seen:
                seen.add(other.surface)
                queues[index].append(other)
    for position in range(max(map(len, queues), default=0)):
        for index, kanji in enumerate(own):
            if position < len(queues[index]):
                node = words.nodes([queues[index][position]], 2)[0]
                if graph.add(node):
                    graph.link(kanji_id(kanji.char), node.id, "kanji_word")

    # 둘째 고리의 단어가 가운데의 다른 구성 한자도 쓰면 그 선도 긋는다.
    kanji_of = _kanji_of_words(session, [key for key in words.point if words.point[key] in graph.nodes])
    for key, items in kanji_of.items():
        for kanji in items:
            if kanji_id(kanji.char) in graph.nodes and words.point[key] != center.id:
                graph.link(kanji_id(kanji.char), words.point[key], "kanji_word")

    _link_relations(session, graph, words)
    return graph.shape("kanji", center.id)


def _kanji_view_of_category(session: Session, category: Category) -> dict:
    graph = Graph()
    words = Words(session, merge=False)
    center = MapNode(category_id(category.id), "category", category.id, category.name, 0, True,
                     count=_category_count(session, category.id))
    graph.add(center)
    members = _category_words(session, [category.id]).get(category.id, [])
    for node in words.nodes(members, 1):
        if graph.add(node):
            graph.link(center.id, node.id, "category_word")
    # 넘쳐서 보이지 않는 단어의 한자도 센다. "더 있다"의 수에 든다.
    kanji_of = _kanji_of_words(session, [member.id for member in members])
    users: dict[str, list[str]] = defaultdict(list)
    found: dict[str, Kanji] = {}
    for member in members:
        for kanji in kanji_of.get(member.id, []):
            found[kanji.char] = kanji
            users[kanji.char].append(word_id(member.id))
    for char in sorted(found, key=lambda char: (-len(users[char]), list(found).index(char))):
        if graph.add(_kanji_node(found[char], 2)):
            for user in users[char]:
                graph.link(user, kanji_id(char), "kanji_word")
    _link_relations(session, graph, words)
    return graph.shape("kanji", center.id)


def _category_count(session: Session, key: int) -> int:
    return session.scalar(select(func.count(WordCategory.id)).where(WordCategory.category_id == key)) or 0


def _category_words(session: Session, category_ids: Iterable[int]) -> dict[int, list[Word]]:
    """카테고리마다 단어. 읽기의 가나 순이다(카테고리 상세와 같다)."""
    category_ids = list(category_ids)
    rows = session.execute(
        select(WordCategory.category_id, Word).join(Word).where(WordCategory.category_id.in_(category_ids))
    ).all() if category_ids else []
    result: dict[int, list[Word]] = defaultdict(list)
    for key, word in rows:
        result[key].append(word)
    for items in result.values():
        items.sort(key=lambda word: (_reading_key(word), word.id))
    return result


def _categories_of(session: Session, word_ids: Iterable[int]) -> dict[int, list[int]]:
    word_ids = list(word_ids)
    rows = session.execute(
        select(WordCategory.word_id, WordCategory.category_id).join(Category)
        .where(WordCategory.word_id.in_(word_ids)).order_by(WordCategory.assigned_by != "나", Category.name)
    ).all() if word_ids else []
    result: dict[int, list[int]] = defaultdict(list)
    for key, category in rows:
        result[key].append(category)
    return result


def _category_view(session: Session, focus_categories: list[int], focus_words: set[int], center: str) -> dict:
    """카테고리마다 단어가 모인다. 가운데의 카테고리 곁에 단어나 관계를 함께 가진 카테고리가 이웃으로 온다."""
    graph = Graph()
    words = Words(session, merge=False)
    if not focus_categories:
        return graph.shape("category", center)

    members = _category_words(session, focus_categories)
    focus_members = {key for category in focus_categories for key in (word.id for word in members.get(category, []))}
    related = _relations(session, focus_members)
    related_ids = {
        other for relation in related for other in (relation.word_a_id, relation.word_b_id)
    } - focus_members
    categories_of = _categories_of(session, focus_members | related_ids)

    # 이웃: 가운데 카테고리의 단어가 함께 든 카테고리와, 관계로 이어진 단어가 든 카테고리.
    score: dict[int, int] = defaultdict(int)
    for key in focus_members | related_ids:
        for category in categories_of.get(key, []):
            if category not in focus_categories:
                score[category] += 1
    names = dict(session.execute(select(Category.id, Category.name).where(
        Category.id.in_([*focus_categories, *score])
    )).all())
    neighbors = sorted(score, key=lambda category: (-score[category], names[category]))[:NEIGHBOR_LIMIT]
    members |= _category_words(session, neighbors)
    counts = dict(session.execute(
        select(WordCategory.category_id, func.count(WordCategory.id))
        .where(WordCategory.category_id.in_([*focus_categories, *neighbors])).group_by(WordCategory.category_id)
    ).all())

    def hub(category: int, focus: bool) -> MapNode:
        return MapNode(category_id(category), "category", category, names[category], 0 if focus else 1, focus,
                       count=counts.get(category, 0))

    shown = [*focus_categories, *neighbors]
    for category in focus_categories:
        graph.add(hub(category, True))
    # 이웃 카테고리와 그 단어 몇 개의 자리는 남겨 둔다. 가운데의 카테고리가 크면 이웃이 하나도 보이지 않게 되기 때문이다.
    for category in neighbors:
        graph.add(hub(category, False))
    # 이웃의 단어: 관계로 이어진 단어가 먼저다. 그 뒤는 카테고리를 돌아가며 하나씩 넣어 한 이웃이 자리를 다 차지하지 않게 한다.
    first = [word for category in neighbors for word in members.get(category, []) if word.id in related_ids]
    by_category = [
        [word for word in members.get(category, []) if word.id not in related_ids and word.id not in focus_members]
        for category in neighbors
    ]
    rest = [items[index] for index in range(max(map(len, by_category), default=0))
            for items in by_category if index < len(items)]
    neighbor_words = list(dict.fromkeys([*first, *rest]))
    reserve = min(len(neighbor_words), sum(min(NEIGHBOR_WORDS, len(items)) for items in by_category) + len(first))

    # 가운데의 단어가 먼저다. 가운데 단어(한자 관점의 가운데를 쓰는 단어 등), 이웃과 함께 든 단어, 관계가 있는 단어의 차례이고,
    # 그 차례가 같으면 카테고리를 돌아가며 하나씩 넣어 한 카테고리가 자리를 다 차지하지 않게 한다.
    def rank(word: Word) -> tuple:
        return (
            word.id not in focus_words,
            not any(other in neighbors for other in categories_of.get(word.id, [])),
            not any(word.id in (relation.word_a_id, relation.word_b_id) for relation in related),
        )

    lists = [sorted(members.get(category, []), key=rank) for category in focus_categories]
    turns = [(rank(word), index, category) for category, items in enumerate(lists) for index, word in enumerate(items)]
    waiting: list[MapNode] = []
    for _, index, category in sorted(turns):
        word = lists[category][index]
        if word.id not in words.point:
            node = words.nodes([word], 1, focus_words)[0]
            if not graph.add(node, NODE_LIMIT - reserve):
                waiting.append(node)
    later: list[MapNode] = []
    for index, word in enumerate(neighbor_words):
        if word.id not in words.point:
            node = words.nodes([word], 2, focus_words)[0]
            if index >= reserve or not graph.add(node):
                later.append(node)
    # 남은 자리는 가운데의 단어, 그 뒤에 이웃의 단어 차례로 채운다.
    for node in [*waiting, *later]:
        graph.add(node)

    member_categories = _categories_of(session, list(words.point))
    for key, point in words.point.items():
        for category in member_categories.get(key, []):
            if category in shown:
                graph.link(category_id(category), point, "category_word")
    _link_relations(session, graph, words)
    return graph.shape("category", center)


def _category_view_of_word(session: Session, word: Word) -> dict:
    categories = _categories_of(session, [word.id]).get(word.id, [])
    return _category_view(session, categories, {word.id}, word_id(word.id))


def _category_view_of_kanji(session: Session, kanji: Kanji) -> dict:
    users = _words_of_kanji(session, [kanji.id]).get(kanji.id, [])
    categories_of = _categories_of(session, [word.id for word in users])
    score: dict[int, int] = defaultdict(int)
    for items in categories_of.values():
        for category in items:
            score[category] += 1
    focus = sorted(score, key=lambda category: (-score[category], category))[:FOCUS_CATEGORY_LIMIT]
    return _category_view(session, focus, {word.id for word in users}, kanji_id(kanji.char))


def _find_category(session: Session, key: str) -> Category | JSONResponse:
    if re.fullmatch(r"[+-]?[0-9]+", key) is None:
        return _error(400, "invalid", "카테고리 id는 숫자여야 한다")
    # 단어와 같이 SQLite가 정수 열과 비교하게 한다. 범위를 넘는 수도 오류 없이 찾지 못할 뿐이다.
    category = session.scalar(select(Category).where(Category.id == key))
    if category is None:
        return _error(404, "not_found", "그런 카테고리가 없다")
    return category


@router.get("/map")
def relation_map(view: str, kind: str, key: str, session: DatabaseSession):
    if view not in ("kanji", "category"):
        return _error(400, "invalid", "관점은 kanji나 category다")
    if kind == "kanji":
        item = _find_kanji(session, key)
    elif kind == "word":
        item = _find_word(session, key)
    elif kind == "category":
        item = _find_category(session, key)
    else:
        return _error(400, "invalid", "가운데는 한자, 단어, 카테고리 가운데 하나다")
    if isinstance(item, JSONResponse):
        return item

    if view == "kanji":
        if isinstance(item, Kanji):
            return _kanji_view_of_kanji(session, item)
        if isinstance(item, Word):
            return _kanji_view_of_word(session, item)
        return _kanji_view_of_category(session, item)
    if isinstance(item, Kanji):
        return _category_view_of_kanji(session, item)
    if isinstance(item, Word):
        return _category_view_of_word(session, item)
    return _category_view(session, [item.id], set(), category_id(item.id))

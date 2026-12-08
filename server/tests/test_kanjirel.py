import gzip
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from test_admin import BACKEND_OPTIONS
from yomori.config import get_settings
from yomori.jmdict.load import load as load_jmdict
from yomori.jmdict.lookup import lookup, open_dictionary
from yomori.kanjirel import lookup as relations
from yomori.kanjirel.load import SIMILAR_SOURCES, load
from yomori.kanjirel.lookup import PartGroup, has_relations, part_groups, radical_of, similar_chars
from yomori.kanjirel.models import DictKanjiPart, DictKanjiSimilar
from yomori.main import create_app
from yomori.models import Kanji

FIXTURES = Path(__file__).parent / "fixtures"
SIMILAR_FIXTURES = {
    "kanjium-lookalikes.txt": "sample-lookalikes.txt",
    "yencken-flashcards.csv": "sample-flashcards.csv",
    "yencken-stroke.csv": "sample-stroke.csv",
    "yencken-radical.csv": "sample-radical.csv",
}
KNOWN = set("青清晴精江林未末亡交月")


def put_sources(directory: Path) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "kanjivg-20260101.xml.gz").write_bytes(gzip.compress((FIXTURES / "sample-kanjivg.xml").read_bytes()))
    for name, fixture in SIMILAR_FIXTURES.items():
        (directory / name).write_bytes((FIXTURES / fixture).read_bytes())


@pytest.fixture
def dictionary(tmp_path, monkeypatch):
    monkeypatch.setenv("YOMORI_DATA_DIR", str(tmp_path / "data"))
    load_jmdict(FIXTURES / "sample-jmdict.json")
    put_sources(get_settings().dictionary_source_dir)
    return load()


def wordbook(chars) -> set[str]:
    return KNOWN & set(chars)


def test_names_match_between_download_and_load():
    from yomori.kanjirel.download import FILES

    assert set(FILES) == set(SIMILAR_SOURCES) == set(SIMILAR_FIXTURES)


def test_load_parts(dictionary):
    assert dictionary == (27, 22)
    with open_dictionary() as connection:
        assert has_relations(connection)
        table = DictKanjiPart.__table__
        rows = {
            (row.char, row.part): (row.phon, row.radical, row.strokes)
            for row in connection.execute(select(table))
        }
    assert rows[("清", "氵")] == (False, True, 3)
    # 안쪽의 부품(龶, 月)은 넣지 않는다. 획은 안쪽까지 센다.
    assert rows[("清", "青")] == (True, False, 8)
    assert ("清", "月") not in rows
    # 소리 부분의 표시가 부품과 다른 글자이면 믿지 않는다. Nelson의 부수도 쓰지 않는다.
    assert rows[("勲", "灬")] == (False, False, 4)
    # 둘로 나뉜 부품은 획을 더하고, 이름 없는 묶음은 건너 그 안을 본다.
    assert rows[("裏", "衣")] == (False, True, 6)
    assert rows[("裏", "里")] == (True, False, 7)
    # 두 번 나오는 부품은 한 줄이다.
    assert rows[("林", "木")] == (False, True, 4)
    # 뒤 조각이 다른 부품의 안에 있어도 획을 더한다. 그 획은 바깥 부품의 획이기도 하다.
    assert (rows[("乗", "千")], rows[("乗", "木")]) == ((False, False, 3), (False, False, 6))
    # 글자 자신의 이름이 붙은 묶음은 건너 그 안을 본다.
    assert rows[("竜", "立")] == (False, False, 5)
    # 글자가 아닌 이름의 묶음은 부품이 아니다.
    assert [part for char, part in rows if char == "原"] == ["厂"]
    # 글자는 id의 코드로 안다. 맨 위 묶음에는 機라고 적혀 있다.
    assert ("橅", "無") in rows and not any(char == "機" for char, _ in rows)


def test_load_keeps_other_tables_and_replaces_its_own(dictionary):
    assert load() == dictionary
    assert lookup("勘案")[0].reading == "かんあん"
    with open_dictionary() as connection:
        table = DictKanjiSimilar.__table__
        rows = connection.execute(select(table.c.char, table.c.other, table.c.source, table.c.score)).all()
    assert len(rows) == 22
    assert ("未", "末", "lookalike", None) in rows and ("青", "肯", "flashcard", None) in rows
    assert ("清", "情", "stroke", 0.909091) in rows and ("精", "清", "radical", 0.7) in rows


def test_radical(dictionary):
    with open_dictionary() as connection:
        # 맨 위에서 갈라지는 부품 가운데 부수인 것이다.
        assert [radical_of(char, connection) for char in "清晴精裏"] == ["氵", "日", "米", "衣"]
        # 갈라지지 않는 한자는 다른 한자에서 부수로 쓰이면 자신이 부수다(林, 機의 木).
        assert radical_of("木", connection) == "木"
        # 青은 어디서도 부수가 아니고 부품도 없다. 모른다.
        assert radical_of("青", connection) is None


def test_similar(dictionary):
    with open_dictionary() as connection:
        # 획의 점수만으로 넘는 것(情, 晴), 두 점수가 함께 넘는 것(消, 精)이다. 精은 거꾸로 적힌 줄의 점수로 넘는다.
        # 江은 획 0.7, 부품 0.64여서 빠진다.
        assert similar_chars("清", connection) == ["情", "晴", "消", "精"]
        # 사람이 고른 것(朱, 木, 末)은 점수가 없어도 들어가고 점수가 더 높은 天보다 먼저다.
        assert similar_chars("未", connection) == ["朱", "木", "末", "天"]
        # 거꾸로도 찾는다.
        assert similar_chars("朱", connection) == ["未"]
        assert similar_chars("肯", connection) == ["青"]
        assert similar_chars("江", connection) == []


def test_part_groups(dictionary):
    with open_dictionary() as connection:
        # 이 한자를 부품으로 쓰는 한자가 먼저다. 부품이 단어장의 한자이면(月) 그 한자도 묶음에 든다.
        # 이 한자만 쓰는 부품이 단어장에 없으면(龶) 묶음이 없다.
        assert part_groups("青", connection, wordbook) == [
            PartGroup("青", None, ["晴", "清", "精"]), PartGroup("月", None, ["月"]),
        ]
        assert part_groups("清", connection, wordbook) == [
            PartGroup("氵", "뜻", ["江"]), PartGroup("青", "소리", ["晴", "精", "青"]),
        ]
        # 소리 부분이 없는 한자의 부수에는 말을 붙이지 않는다. 단어장에 없는 한자(橅)는 빠진다.
        assert part_groups("未", connection, wordbook) == [PartGroup("木", None, ["林"])]
        # 두 획짜리 부품으로는 묶지 않는다.
        assert part_groups("亡", connection, wordbook) == []
        assert part_groups("無", connection, wordbook) == []


def test_part_strokes_use_the_largest_count(dictionary):
    # 같은 부품의 획수가 한자마다 다르게 적혀 있으면 큰 쪽으로 본다. 어느 줄을 먼저 읽든 같다.
    from sqlalchemy import URL, create_engine, insert

    engine = create_engine(URL.create("sqlite", database=str(get_settings().dictionary_path)))
    with engine.begin() as connection:
        connection.execute(insert(DictKanjiPart.__table__), [
            {"char": "阡", "part": "千", "phon": True, "radical": False, "strokes": 3},
            {"char": "舌", "part": "千", "phon": False, "radical": False, "strokes": 2},
        ])
    engine.dispose()
    with open_dictionary() as connection:
        assert part_groups("舌", connection, lambda chars: set("舌阡乗") & set(chars)) == [
            PartGroup("千", None, ["乗", "阡"]),
        ]


def test_part_groups_skip_common_parts(dictionary, monkeypatch):
    monkeypatch.setattr(relations, "PART_LIMIT", 3)
    with open_dictionary() as connection:
        # 青을 쓰는 한자가 단어장에 넷(青, 清, 晴, 精)이다.
        assert part_groups("清", connection, wordbook) == [PartGroup("氵", "뜻", ["江"])]
        assert part_groups("青", connection, wordbook) == [PartGroup("月", None, ["月"])]
        assert part_groups("清", connection, lambda chars: set("清晴青") & set(chars)) == [
            PartGroup("青", "소리", ["晴", "青"]),
        ]


def test_jmdict_reload_keeps_relations_when_sources_are_in_the_folder(dictionary):
    load_jmdict(FIXTURES / "sample-jmdict.json")
    with open_dictionary() as connection:
        assert similar_chars("末", connection) == ["未"]


def test_load_says_what_is_missing(tmp_path, monkeypatch):
    monkeypatch.setenv("YOMORI_DATA_DIR", str(tmp_path / "data"))
    with pytest.raises(FileNotFoundError, match="yomori.kanjirel.download"):
        load()
    put_sources(get_settings().dictionary_source_dir)
    with pytest.raises(FileNotFoundError, match="yomori.jmdict.load"):
        load()


def test_download_saves_under_fixed_names(tmp_path, monkeypatch):
    from yomori.kanjirel import download

    monkeypatch.setenv("YOMORI_DATA_DIR", str(tmp_path / "data"))
    remote = tmp_path / "remote"
    put_sources(remote)
    release = tmp_path / "release.json"
    release.write_text(json.dumps({"assets": [
        {"name": "kanjivg-20260101-all.zip", "browser_download_url": (remote / "none").as_uri()},
        {"name": "kanjivg-20260101.xml.gz", "browser_download_url": (remote / "kanjivg-20260101.xml.gz").as_uri()},
    ]}), encoding="utf-8")
    monkeypatch.setattr(download, "KANJIVG_RELEASE_URL", release.as_uri())
    monkeypatch.setattr(download, "FILES", {name: (remote / name).as_uri() for name in download.FILES})

    saved = download.download()

    directory = get_settings().dictionary_source_dir
    assert [path.name for path in saved] == ["kanjivg-20260101.xml.gz", *download.FILES]
    assert sorted(path.name for path in directory.iterdir()) == sorted(path.name for path in saved)
    load_jmdict(FIXTURES / "sample-jmdict.json")
    with open_dictionary() as connection:
        assert has_relations(connection)


@pytest.fixture
def client(database):
    with TestClient(create_app(), backend_options=BACKEND_OPTIONS) as client:
        yield client


def add_kanji(session) -> None:
    session.add_all([
        Kanji(char="清", status="등록", book_id="0003"),
        Kanji(char="青", status="등록", book_id="0001"),
        Kanji(char="精", status="등록", book_id="0002", needs_review=True),
        Kanji(char="情", status="등록", book_id="0004"),
        Kanji(char="晴", status="임시"),
        Kanji(char="江", status="임시"),
    ])
    session.commit()


def test_kanji_detail_relations(session, client):
    load_jmdict(FIXTURES / "sample-jmdict.json")
    put_sources(get_settings().dictionary_source_dir)
    load()
    add_kanji(session)

    blue = {"char": "青", "status": "등록", "has_review": False}
    fine = {"char": "精", "status": "등록", "has_review": True}
    sunny = {"char": "晴", "status": "임시", "has_review": False}
    detail = client.get("/api/kanji/清").json()
    assert detail["radical"] == "氵"
    # 닮은 순서다. 단어장에 없는 消는 빠진다.
    assert detail["similar"] == [{"char": "情", "status": "등록", "has_review": False}, sunny, fine]
    # 묶음 안은 한자 목록의 순서다.
    assert detail["same_part"] == [
        {"part": "氵", "role": "뜻", "kanji": [{"char": "江", "status": "임시", "has_review": False}]},
        {"part": "青", "role": "소리", "kanji": [blue, fine, sunny]},
    ]
    # 임시 한자도 같다.
    detail = client.get("/api/kanji/晴").json()
    assert detail["radical"] == "日"
    assert [card["char"] for card in detail["similar"]] == ["清"]
    assert detail["same_part"] == [{"part": "青", "role": "소리", "kanji": [
        blue, fine, {"char": "清", "status": "등록", "has_review": False},
    ]}]
    detail = client.get("/api/kanji/青").json()
    assert detail["radical"] is None
    assert (detail["similar"], [group["part"] for group in detail["same_part"]]) == ([], ["青"])
    assert [card["char"] for card in detail["same_part"][0]["kanji"]] == ["精", "清", "晴"]


def test_kanji_detail_without_relations(session, client):
    add_kanji(session)
    # 사전 파일이 없을 때.
    detail = client.get("/api/kanji/清").json()
    assert (detail["radical"], detail["similar"], detail["same_part"]) == (None, [], [])
    # 사전은 있는데 한자 관계를 넣지 않았을 때.
    load_jmdict(FIXTURES / "sample-jmdict.json")
    detail = client.get("/api/kanji/清").json()
    assert (detail["radical"], detail["similar"], detail["same_part"]) == (None, [], [])

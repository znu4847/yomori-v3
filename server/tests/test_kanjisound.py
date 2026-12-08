import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, insert, select

from test_admin import BACKEND_OPTIONS
from test_kanjirel import FIXTURES, put_sources
from yomori.config import get_settings
from yomori.jmdict.load import load as load_jmdict
from yomori.jmdict.lookup import open_dictionary
from yomori.kanjirel.load import load as load_relations
from yomori.kanjirel.models import DictKanjiPart
from yomori.kanjisound import download
from yomori.kanjisound.load import load, sound_rows
from yomori.kanjisound.lookup import SoundGroup, has_sounds, sound_groups
from yomori.kanjisound.models import DictKanjiSound
from yomori.kanjisound.readings import matching, similar
from yomori.main import create_app
from yomori.models import Kanji

KNOWN = set("構講青清精情暑煮緒裏理林木皿")


def put_source(directory) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    (directory / download.SOURCE_NAME).write_bytes((FIXTURES / "sample-kanjium-kanjidict.txt").read_bytes())


def put_kanjidic(directory) -> None:
    # Kanjium에 없는 한자의 음독을 KANJIDIC2에서 가져오는지 보려고 한자 사전도 넣는다.
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "kanjidic2-en-3.6.2+1.json").write_bytes((FIXTURES / "sample-kanjidic.json").read_bytes())


@pytest.fixture
def dictionary(tmp_path, monkeypatch):
    monkeypatch.setenv("YOMORI_DATA_DIR", str(tmp_path / "data"))
    put_kanjidic(get_settings().dictionary_source_dir)
    load_jmdict(FIXTURES / "sample-jmdict.json")
    directory = get_settings().dictionary_source_dir
    put_sources(directory)
    load_relations()
    put_source(directory)
    return load()


def wordbook(chars) -> set[str]:
    return KNOWN & set(chars)


def groups(char: str) -> list[SoundGroup]:
    with open_dictionary() as connection:
        return sound_groups(char, connection, wordbook)


@pytest.mark.parametrize(("first", "second"), [
    ("コウ", "コウ"), ("コウ", "ゴウ"), ("ハン", "バン"), ("ハン", "パン"), ("バン", "パン"),
    ("ショウ", "ジョウ"), ("コウ", "コ"), ("ゴ", "コウ"), ("セイ", "セ"), ("キュウ", "キュ"),
    ("ガク", "ガッ"), ("ハツ", "ハッ"), ("イチ", "イッ"), ("ハッ", "バツ"),
])
def test_similar_readings(first, second):
    assert similar(first, second) and similar(second, first)


@pytest.mark.parametrize(("first", "second"), [
    # 탁음·반탁음·장음·촉음 밖의 차이는 넓히지 않는다.
    ("コウ", "キョウ"), ("シャ", "ショ"), ("ハク", "ハツ"), ("ク", "コウ"), ("セイ", "シン"), ("ガク", "ガ"),
    ("トウ", "トン"), ("ハン", "ハ"),
])
def test_not_similar_readings(first, second):
    assert not similar(first, second) and not similar(second, first)


def test_matching_keeps_own_order():
    assert matching(["セイ", "ショウ"], ["ジョウ", "セイ"]) == ["セイ", "ショウ"]
    assert matching(["シャ"], ["ショ", "チョ"]) == []


def test_load(dictionary):
    with open_dictionary() as connection:
        assert has_sounds(connection)
        rows = {row.char: row for row in connection.execute(select(DictKanjiSound.__table__))}
    assert dictionary["kanjium"] == 17
    # 상용한자는 상용 음독이다. 덜 쓰는 음독의 `*`는 뗀다.
    assert (rows["清"].phonetic, rows["清"].source, rows["清"].on) == ("青", "kanjium", ["セイ", "ショウ"])
    assert (rows["清"].jouyou, rows["清"].frequency) == (True, 400)
    # 상용한자가 아니면 음독 전부다. 들어온 때의 표시는 뗀다. 옛 글자꼴의 상용한자는 상용한자가 아니다.
    assert (rows["搜"].on, rows["搜"].jouyou, rows["瘦"].on) == (["ソウ"], False, ["ソウ", "シュウ"])
    # 상용 음독이 없는 상용한자는 음독이 없다.
    assert rows["皿"].on == []
    # 호환 한자로 다시 적힌 줄은 같은 글자다. 먼저 나온 줄을 쓴다.
    assert "暑" not in rows and rows["暑"].jouyou
    # 음부가 단어장의 한자가 아니어도 줄이 있다.
    assert (rows["冓"].phonetic, rows["冓"].on) == (None, [])
    # Kanjium에 없는 한자는 KANJIDIC2의 음독이다.
    assert rows["学"].on == ["ガク"] and rows["学"].source is None
    # Unicode에 없는 음부는 음부로 치지 않는다.
    assert rows["交"].source != "kanjium" and rows["交"].phonetic != ""


def test_load_picks_phonetic_from_parts(dictionary):
    with open_dictionary() as connection:
        rows = {row.char: row for row in connection.execute(select(DictKanjiSound.__table__))}
    # 裏는 Kanjium에 음부가 없다. 부수가 아닌 부품 里의 음독(リ)이 같다.
    assert (rows["裏"].phonetic, rows["裏"].source) == ("里", "kanjivg")
    # 林의 木은 부수라서 음독(モク, 시험을 위해 지어낸 것)이 같아도 음부가 아니다.
    assert (rows["林"].phonetic, rows["林"].source) == (None, None)
    # Kanjium에 음부가 있으면 그것을 쓴다.
    assert rows["清"].source == "kanjium"
    assert dictionary["kanjivg"] == sum(row.source == "kanjivg" for row in rows.values())


def test_sound_groups(dictionary):
    # 단어장의 한자와 사전에만 있는 상용한자(흔한 순서)다. 음부 冓는 음독이 없어 들지 않는다.
    assert groups("構") == [SoundGroup("冓", ["コウ"], ["講"], ["購", "溝"])]
    # 음부를 음부 자신이 쓰면 묶음은 하나다. 맞은 음독은 이 한자의 순서다.
    assert groups("青") == [SoundGroup("青", ["セイ", "ショウ"], ["清", "精", "情"], ["晴"])]
    assert groups("情") == [SoundGroup("青", ["ジョウ", "セイ"], ["青", "清", "精"], ["晴"])]
    # 음독이 다른 한자는 들지 않는다. 暑(ショ)의 묶음에 煮(シャ)가 없다.
    assert groups("暑") == [SoundGroup("者", ["ショ"], ["緒"], [])]
    assert groups("煮") == [SoundGroup("者", ["シャ"], [], ["者"])]
    # 상용한자가 아니고 단어장에도 없는 한자(搜, 瘦)는 보이지 않는다.
    assert groups("捜") == []
    # 부품에서 고른 음부도 같다.
    assert groups("裏") == [SoundGroup("里", ["リ"], ["理"], ["里"])]
    assert groups("理") == [SoundGroup("里", ["リ"], ["裏"], ["里"])]
    # 음독이 없는 한자, 사전에 없는 한자.
    assert groups("皿") == [] and groups("〆") == []


def test_load_replaces_its_own_table_and_keeps_others(dictionary):
    assert load() == dictionary
    with open_dictionary() as connection:
        assert connection.exec_driver_sql("select count(*) from dict_kanji_part").scalar() > 0
        assert connection.exec_driver_sql("select count(*) from dict_kanji").scalar() > 0


def test_jmdict_reload_keeps_sounds_when_the_source_is_in_the_folder(dictionary):
    load_jmdict(FIXTURES / "sample-jmdict.json")
    assert groups("裏") == [SoundGroup("里", ["リ"], ["理"], ["里"])]


def test_load_says_what_is_missing(tmp_path, monkeypatch):
    monkeypatch.setenv("YOMORI_DATA_DIR", str(tmp_path / "data"))
    with pytest.raises(FileNotFoundError, match="kanjisound.download"):
        load()
    put_source(get_settings().dictionary_source_dir)
    with pytest.raises(FileNotFoundError, match="jmdict.load"):
        load()


def test_download_saves_under_a_fixed_name(tmp_path, monkeypatch):
    monkeypatch.setenv("YOMORI_DATA_DIR", str(tmp_path / "data"))
    seen = []

    def fake_save(url, destination):
        seen.append(url)
        destination.write_text("")
        return destination

    monkeypatch.setattr(download, "_save", fake_save)
    path = download.download()
    assert (path.name, seen) == (download.SOURCE_NAME, [download.SOURCE_URL])


@pytest.fixture
def client(database):
    with TestClient(create_app(), backend_options=BACKEND_OPTIONS) as client:
        yield client


def add_kanji(session) -> None:
    session.add_all([
        Kanji(char="清", status="등록", book_id="0003"),
        Kanji(char="青", status="등록", book_id="0001"),
        Kanji(char="精", status="등록", book_id="0002", needs_review=True),
        Kanji(char="情", status="임시"),
        Kanji(char="構", status="등록", book_id="0005"),
    ])
    session.commit()


def test_kanji_detail_same_sound(session, client):
    load_jmdict(FIXTURES / "sample-jmdict.json")
    directory = get_settings().dictionary_source_dir
    put_sources(directory)
    load_relations()
    put_source(directory)
    load()
    add_kanji(session)

    detail = client.get("/api/kanji/清").json()
    # 묶음 안은 한자 목록의 순서다. 임시 한자가 뒤다. 사전에만 있는 상용한자는 글자만이다.
    assert detail["same_sound"] == [{
        "phonetic": "青",
        "readings": ["セイ", "ショウ"],
        "kanji": [
            {"char": "青", "status": "등록", "has_review": False},
            {"char": "精", "status": "등록", "has_review": True},
            {"char": "情", "status": "임시", "has_review": False},
        ],
        "others": ["晴"],
    }]
    # 단어장의 한자가 없어도 사전에만 있는 한자가 있으면 묶음이 있다.
    assert client.get("/api/kanji/構").json()["same_sound"] == [
        {"phonetic": "冓", "readings": ["コウ"], "kanji": [], "others": ["講", "購", "溝"]},
    ]


def test_kanji_detail_without_sounds(session, client):
    add_kanji(session)
    # 사전 파일이 없을 때.
    assert client.get("/api/kanji/清").json()["same_sound"] == []
    # 사전은 있는데 음부를 넣지 않았을 때.
    load_jmdict(FIXTURES / "sample-jmdict.json")
    assert client.get("/api/kanji/清").json()["same_sound"] == []


def kanjium_line(char: str, reg_on: str, onyomi: str, *, shape: str = "", jouyou: bool = True) -> str:
    fields = [""] * 24
    fields[0], fields[5], fields[6], fields[8] = char, shape, reg_on, onyomi
    fields[12] = "Jōyō (1st grade of junior high school)" if jouyou else "Hyōgaiji"
    return "\t".join(fields)


def test_phonetic_from_parts_is_strict_without_the_phon_mark(tmp_path):
    # 실제 사전에서 대체 규칙이 잘못 고르던 것들이다. 줄은 시험을 위해 줄여 적었다.
    source = tmp_path / download.SOURCE_NAME
    source.write_text("\n".join([
        kanjium_line("湿", "シツ", "シツ(漢)"), kanjium_line("日", "ニチ、ジツ", "ニチ(呉)、ジツ(漢)"),
        kanjium_line("直", "チョク、ジキ", "チョク(漢)、ジキ(呉)"), kanjium_line("十", "ジュウ、ジッ", "ジュウ(呉)"),
        kanjium_line("汁", "ジュウ", "ジュウ(呉)"),
        kanjium_line("至", "シ", "シ(漢)", shape="Pictograph"), kanjium_line("𠫔", "", "シ(漢)", jouyou=False),
        kanjium_line("但", "タン", "タン(漢)"), kanjium_line("旦", "タン、ダン", "タン(漢)"),
        kanjium_line("診", "シン", "シン(漢)"), kanjium_line("人", "ジン、ニン", "ジン(漢)"),
    ]) + "\n", encoding="utf-8")
    engine = create_engine("sqlite://")
    with engine.begin() as connection:
        DictKanjiPart.__table__.create(connection)
        connection.execute(insert(DictKanjiPart.__table__), [
            # 소리 부분의 표시가 없고 음독이 탁음만 다르다.
            {"char": "湿", "part": "日", "phon": False, "radical": False, "strokes": 4},
            # 두 획짜리 부품. 표시가 있으면 쓴다(汁의 十), 없으면 쓰지 않는다(直의 十, 診의 人).
            {"char": "直", "part": "十", "phon": False, "radical": False, "strokes": 2},
            {"char": "汁", "part": "十", "phon": True, "radical": False, "strokes": 2},
            {"char": "診", "part": "人", "phon": False, "radical": False, "strokes": 2},
            # 상형자라고 적힌 한자(획수는 이 규칙만 보려고 지어낸 것).
            {"char": "至", "part": "𠫔", "phon": False, "radical": False, "strokes": 3},
            # 표시가 없어도 세 획 이상이고 음독이 똑같으면 쓴다.
            {"char": "但", "part": "旦", "phon": False, "radical": False, "strokes": 5},
        ])
        rows = {row["char"]: row for row in sound_rows(connection, source)}
    engine.dispose()
    assert {char: rows[char]["phonetic"] for char in "湿直汁診至但"} == {
        "湿": None, "直": None, "汁": "十", "診": None, "至": None, "但": "旦",
    }

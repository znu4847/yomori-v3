from pathlib import Path

import pytest
from sqlalchemy import select

from yomori.config import get_settings
from yomori.importer.run import ImportUnavailable, run_import
from yomori.jmdict.load import load
from yomori.jmdict.lookup import lookup, open_dictionary
from yomori.kanjidic.load import load as load_kanji
from yomori.kanjidic.lookup import has_kanji_dictionary, lookup_kanji
from yomori.models import Run

FIXTURES = Path(__file__).parent / "fixtures"
SAMPLE = FIXTURES / "sample-jmdict.json"
KANJI_SAMPLE = FIXTURES / "sample-kanjidic.json"


@pytest.fixture
def data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("YOMORI_DATA_DIR", str(tmp_path))
    return tmp_path


def test_load_and_lookup(data_dir):
    load(SAMPLE)
    with open_dictionary() as connection:
        assert not has_kanji_dictionary(connection)
    assert load_kanji(KANJI_SAMPLE) == 13
    with open_dictionary() as connection:
        assert has_kanji_dictionary(connection)
        found = lookup_kanji("叩峠〆無", connection)
    assert set(found) == {"叩", "峠", "〆"}
    knock = found["叩"]
    assert (knock.on, knock.kun, knock.korean) == (["コウ"], ["たた.く", "はた.く", "すぎ"], ["고"])
    # 카드의 음과 훈과 같은 꼴: 점은 보내는 가나의 자리이고, 앞뒤의 줄표는 뗀다.
    assert knock.readings == [
        ("음", "コウ", ""), ("훈", "たたく", "叩く"), ("훈", "はたく", "叩く"), ("훈", "すぎ", "叩"),
    ]
    with open_dictionary() as connection:
        day = lookup_kanji("日", connection)["日"]
    assert day.readings[2:] == [("훈", "ひ", "日"), ("훈", "び", "日"), ("훈", "か", "日")]
    assert (found["峠"].on, found["峠"].korean, found["〆"].readings) == ([], [], [])
    with open_dictionary() as connection:
        # 連声으로 바뀐 음(`-ノウ`)은 후보로 쓰지 않는다.
        assert lookup_kanji("応", connection)["応"].readings == [("음", "オウ", "")]
    # 한자 사전을 다시 넣어도 JMdict의 표는 그대로다.
    assert load_kanji(KANJI_SAMPLE) == 13
    assert lookup("勘案")[0].reading == "かんあん"


def test_jmdict_reload_keeps_kanji_when_source_is_in_the_folder(data_dir):
    source_dir = get_settings().dictionary_source_dir
    source_dir.mkdir()
    (source_dir / "kanjidic2-en-3.6.2+1.json").write_bytes(KANJI_SAMPLE.read_bytes())
    load(SAMPLE)
    with open_dictionary() as connection:
        assert set(lookup_kanji("叩", connection)) == {"叩"}


def test_load_without_source_says_how_to_get_it(data_dir):
    with pytest.raises(FileNotFoundError, match="yomori.kanjidic.download"):
        load_kanji()


def test_import_needs_kanji_dictionary(session, tmp_path, monkeypatch):
    notes = tmp_path / "notes"
    notes.mkdir()
    monkeypatch.setenv("YOMORI_NOTES_DIR", str(notes))
    load(SAMPLE)
    with pytest.raises(ImportUnavailable, match="한자 사전"):
        run_import(session, get_settings())
    assert list(session.scalars(select(Run))) == []

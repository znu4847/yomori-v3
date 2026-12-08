import json
from pathlib import Path

import pytest

SAMPLE = Path(__file__).parent / "fixtures" / "sample-jmdict.json"


@pytest.fixture
def dictionary(tmp_path, monkeypatch):
    from yomori.jmdict.load import load

    monkeypatch.setenv("YOMORI_DATA_DIR", str(tmp_path))
    assert load(SAMPLE) == (8, "2026-11-23")
    return tmp_path / "jmdict.sqlite3"


def test_kanan(dictionary):
    from yomori.jmdict.lookup import lookup

    candidate, = lookup("勘案", dictionary)
    assert candidate.reading == "かんあん"
    assert candidate.common
    assert candidate.pos == ["n", "vs", "vt"]
    assert candidate.pos_labels == ["noun (common) (futsuumeishi)", "noun or participle which takes the aux. verb suru", "transitive verb"]
    assert candidate.glosses == [["taking into consideration", "giving consideration (to)"]]


def test_reading_and_sense_restrictions(dictionary):
    from yomori.jmdict.lookup import lookup

    candidates = lookup("明日")
    assert [candidate.reading for candidate in candidates] == ["あした", "あす", "みょうにち"]
    assert candidates[0].entry_id == "1584660"
    assert [candidate.reading for candidate in candidates if ["near future"] in candidate.glosses] == ["あす"]

    half_slice, = lookup("半片")
    assert half_slice.reading == "はんぺん"
    assert ["half a slice", "half a ticket", "ticket stub"] in half_slice.glosses
    assert [candidate.reading for candidate in lookup("半平")] == ["はんぺん", "はんぺい"]
    assert lookup("半平")[0].glosses == [["pounded fish cake"]]
    assert [candidate.reading for candidate in lookup("々")] == ["のま"]
    assert [candidate.reading for candidate in lookup("ノマ")] == ["ノマ"]


def test_kana_lookup_and_merged_entries(dictionary):
    from yomori.jmdict.lookup import lookup

    candidate, = lookup("とっくに")
    assert candidate.reading == "とっくに" and candidate.common
    assert not lookup("疾っくに")[0].common

    merged, = lookup("すむ")
    assert merged.entry_id == "1295070"
    assert merged.pos == ["v5m", "vi"]
    assert merged.glosses[0][0] == "to finish"
    assert merged.glosses[-1][0] == "to live (of humans)"


def test_kana_lookup_respects_kanji_sense_restrictions(dictionary):
    from yomori.jmdict.lookup import lookup

    hanpei, = lookup("はんぺい", dictionary)
    assert hanpei.glosses == [["pounded fish cake"]]
    hanpen, = lookup("はんぺん", dictionary)
    assert hanpen.glosses == [["pounded fish cake"], ["half a slice", "half a ticket", "ticket stub"]]
    assert lookup("あす", dictionary)[0].glosses == [["tomorrow"], ["near future"]]
    assert lookup("あした", dictionary)[0].glosses == [["tomorrow"]]


def test_common_readings_sort_first(dictionary):
    from yomori.jmdict.lookup import lookup

    candidates = lookup("半月", dictionary)
    assert [(candidate.reading, candidate.common) for candidate in candidates] == [
        ("はんつき", True),
        ("はんげつ", False),
    ]


def test_missing_word_and_missing_file(dictionary):
    from yomori.jmdict.lookup import lookup

    assert lookup("辞書に無い", dictionary) == []
    with pytest.raises(FileNotFoundError, match=r"python -m yomori\.jmdict\.load"):
        lookup("勘案", dictionary.with_name("missing.sqlite3"))
    assert not dictionary.with_name("missing.sqlite3").exists()


def test_reload_and_failed_replacement(dictionary, tmp_path):
    from yomori.jmdict.load import load
    from yomori.jmdict.lookup import lookup

    assert load(SAMPLE) == (8, "2026-11-23")
    broken = tmp_path / "broken.json"
    broken.write_text('{"words": [{"id": "1"}]}', encoding="utf-8")
    with pytest.raises(KeyError):
        load(broken)
    assert sorted(tmp_path.glob("*.sqlite3*")) == [dictionary]
    assert lookup("勘案")[0].reading == "かんあん"


@pytest.mark.parametrize("version", ["3.6.2", "3.6.2+20261123231529"])
def test_download_uses_full_asset_and_fixed_filename(tmp_path, monkeypatch, version):
    import json
    from zipfile import ZipFile

    from yomori.jmdict import download
    from yomori.jmdict.load import latest_source

    archive = tmp_path / "asset.zip"
    with ZipFile(archive, "w") as stream:
        stream.writestr("README.txt", "")
        stream.writestr("../outside.json", '{"words": []}')
    release = tmp_path / "release.json"
    other_assets = [
        f"jmdict-eng-common-{version}.json.zip",
        f"jmdict-examples-eng-{version}.json.zip",
        f"jmdict-eng-{version}.json.tgz",
    ]
    assets = [
        {"name": name, "browser_download_url": (tmp_path / name).as_uri()}
        for name in other_assets
    ]
    assets.append({"name": f"jmdict-eng-{version}.json.zip", "browser_download_url": archive.as_uri()})
    release.write_text(json.dumps({"assets": assets}))
    monkeypatch.setattr(download, "LATEST_RELEASE_URL", release.as_uri())
    data_dir = tmp_path / "data"
    monkeypatch.setenv("YOMORI_DATA_DIR", str(data_dir))
    path = download.download()
    assert path == data_dir / "jmdict" / f"jmdict-eng-{version}.json"
    assert path.read_text() == '{"words": []}'
    assert latest_source(data_dir / "jmdict") == path
    assert not (data_dir / "outside.json").exists()


def test_load_without_path_uses_newest_download(tmp_path, monkeypatch):
    import os
    from shutil import copyfile

    from yomori.jmdict.load import load

    monkeypatch.setenv("YOMORI_DATA_DIR", str(tmp_path))
    sources = tmp_path / "jmdict"
    sources.mkdir()
    old = sources / "jmdict-eng-3.6.1.json"
    old.touch()
    os.utime(old, (0, 0))
    copyfile(SAMPLE, sources / "jmdict-eng-3.6.2.json")
    assert load() == (8, "2026-11-23")


def test_invalid_document_does_not_leave_temporary_file(dictionary, tmp_path):
    from yomori.jmdict.load import load

    broken = tmp_path / "no-words.json"
    broken.write_text("{}", encoding="utf-8")
    with pytest.raises(KeyError):
        load(broken)
    assert list(tmp_path.glob("*.sqlite3*")) == [dictionary]


def test_forms_keep_their_spelling_tags(dictionary):
    import sqlite3

    with sqlite3.connect(dictionary) as connection:
        rows = connection.execute(
            "SELECT surface, reading, is_kanji, tags FROM dict_form WHERE surface IN ('疾っくに', 'とっくに', '濟む')"
            " ORDER BY id",
        ).fetchall()
    tags = {(surface, reading, bool(is_kanji)): json.loads(value) for surface, reading, is_kanji, value in rows}
    assert tags[("疾っくに", "とっくに", True)] == ["rK"]
    assert tags[("とっくに", "とっくに", False)] == []
    assert tags[("濟む", "すむ", True)] == ["sK"]


def test_lookup_reads_a_dictionary_made_before_the_tags(dictionary):
    import sqlite3

    from yomori.jmdict.lookup import lookup

    # 39 전에 만든 사전에는 tags가 없다. 다시 만들기 전에도 찾기는 돈다.
    with sqlite3.connect(dictionary) as connection:
        connection.execute("ALTER TABLE dict_form DROP COLUMN tags")
    assert lookup("勘案", dictionary)[0].reading == "かんあん"

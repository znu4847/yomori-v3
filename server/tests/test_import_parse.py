from hashlib import sha256
from unicodedata import normalize

import pytest

from yomori.importer.parse import read_notes, split_glosses
from yomori.importer.readings import infer_reading_types
from yomori.jmdict.pos import pos_names


def test_card_example_and_memo(tmp_path):
    card_text = """## 明 밝을 명
0001
### 음독
説明 せつめい 설명
証明 しょうめい 증명

### 훈독
明かり あかり 불빛
夜明け よあけ 새벽

### 특
明日 あした 내일
明日 あす

[[あく#제목|별명]]
### 음
めい・みょう

### 훈
明かり あかり
明るい あかるい

---
"""
    (tmp_path / "0001.md").write_bytes(("\ufeff" + card_text.replace("\n", "\r\n")).encode())
    (tmp_path / "notes").mkdir()
    (tmp_path / "notes" / normalize("NFD", "が.md")).write_bytes(b"\xef\xbb\xbf  memo\r\n")
    (tmp_path / "_history.md").write_bytes(b"\xff")

    notes = read_notes(tmp_path)
    card, = notes.cards
    assert (card.char, card.book_id, card.meaning) == ("明", "0001", "밝을 명")
    assert [(word.surface, word.reading, word.section, word.order) for word in card.words] == [
        ("説明", "せつめい", "음독", 1), ("証明", "しょうめい", "음독", 2),
        ("明かり", "あかり", "훈독", 3), ("夜明け", "よあけ", "훈독", 4),
        ("明日", "あした", "특", 5), ("明日", "あす", "특", 6),
    ]
    assert card.words[-1].glosses == ["내일"]
    assert card.readings == [
        ("음", "めい", ""), ("음", "みょう", ""), ("훈", "あかり", "明かり"),
        ("훈", "あかるい", "明るい"),
    ]
    assert [(link.name, link.line) for link in card.links] == [("あく", 15)]
    assert card.source_hash == sha256("\n".join(
        line for line in card_text.splitlines() if line and line != "---"
    ).encode()).hexdigest()
    memo, = notes.memos
    assert (memo.slug, memo.original) == ("が", "  memo\r\n")
    assert memo.source_hash == sha256(memo.original.encode()).hexdigest()
    assert notes.unreadable == notes.fixed == []


def test_glosses():
    assert split_glosses(" 불빛(희미한, 밝은 것)，불빛、 (둘, 셋), 새벽（이른, 늦은 새벽）,,") == [
        "불빛(희미한, 밝은 것)", "(둘, 셋)", "새벽（이른, 늦은 새벽）",
    ]


def test_fixes_and_vocabulary(tmp_path):
    (tmp_path / "0001.md").write_text(
        "##  明 밝을 명\n0001\n### 음\nめい, みょう･ミン\n"
        "### 음독\n\u200b 明日\u3000あした  내일 \n\t \n##日 날 일\n0002\n"
    )
    vocabulary = tmp_path / normalize("NFD", "어휘")
    vocabulary.mkdir()
    (vocabulary / normalize("NFD", "시간.md")).write_text(
        "とっくに 벌써, 진작에\n急きょ きゅうきょ 급히\n急きょ キュウキョ\n"
    )
    (tmp_path / normalize("NFD", "_분류.md")).write_text(" 시간\n도구\n시간\n")
    notes = read_notes(tmp_path)
    assert notes.categories == ["시간", "도구"]
    note, = notes.vocabulary
    assert (note.file, note.category) == ("어휘/시간.md", "시간")
    assert [(word.surface, word.reading, word.glosses) for word in note.words] == [
        ("とっくに", "とっくに", ["벌써", "진작에"]),
        ("急きょ", "きゅうきょ", ["급히"]), ("急きょ", "キュウキョ", ["급히"]),
    ]
    assert notes.cards[0].readings == [("음", letter, "") for letter in ["めい", "みょう", "ミン"]]
    broken = "\u200b 明日\u3000あした  내일 "
    assert [(fix["file"], fix["line"], fix["text"], fix["fix"]) for fix in notes.fixed] == [
        ("0001.md", 1, "##  明 밝을 명", "제목의 공백"),
        ("0001.md", 4, "めい, みょう･ミン", "가운뎃점"),
        *(("0001.md", 6, broken, fix) for fix in [
            "제어 문자", "전각 공백", "앞뒤 공백", "이어진 공백",
        ]),
        ("0001.md", 8, "##日 날 일", "제목의 공백"),
        ("_분류.md", 1, " 시간", "앞뒤 공백"),
    ]


def test_unreadable_blocks_and_lines(tmp_path):
    (tmp_path / "0001.md").write_text(
        "머리말\n## 明 밝을 명\n0001\n섹션 밖\n### 음독\n"
        "- 説明 せつめい\n説明\n説明 설명\n説明 せつめい 설명\n#### 설명\n"
        "### 기타\n\n설명\n## 明日 내일\n0002\n## 日 날 일\n12\n"
        "## 明 밝을 명\n0003\n## 説\n0004\n### 음\n한글\n### 훈\n説明 설명\n"
    )
    notes = read_notes(tmp_path)
    assert [card.char for card in notes.cards] == ["明", "説"]
    assert notes.cards[-1].meaning is None
    assert [word.order for word in notes.cards[0].words] == [1]
    assert [(x["line"], x["end_line"], x["text"], x["reason"]) for x in notes.unreadable] == [
        (1, 1, "머리말", "카드 밖의 줄"),
        (4, 4, "섹션 밖", "섹션 밖의 줄"),
        (6, 6, "- 説明 せつめい", "단어 줄이 아니다"),
        (7, 7, "説明", "낱말이 하나뿐이다"),
        (8, 8, "説明 설명", "읽기가 없다"),
        (10, 10, "#### 설명", "모르는 제목"),
        (11, 13, "### 기타\n설명", "모르는 섹션"),
        (14, 15, "## 明日 내일\n0002", "제목의 첫 낱말이 한자 한 글자가 아니다"),
        (16, 17, "## 日 날 일\n12", "ID가 숫자 네 자리가 아니다"),
        (18, 19, "## 明 밝을 명\n0003", "같은 한자의 카드가 이미 있다"),
        (23, 23, "한글", "음이 가나가 아니다"),
        (25, 25, "説明 설명", "훈 줄은 표기와 읽기다"),
    ]
    assert all(x["file"] == "0001.md" for x in notes.unreadable)


def test_empty_level_two_title_starts_an_unreadable_block(tmp_path):
    (tmp_path / "0001.md").write_text(
        "## 明 밝을 명\n0001\n### 특\n明日 あした 내일\n## \n0002\n### 음\nにち\n"
    )
    notes = read_notes(tmp_path)
    card, = notes.cards
    assert card.readings == []
    assert notes.unreadable == [{
        "file": "0001.md", "line": 5, "end_line": 8, "text": "## \n0002\n### 음\nにち",
        "reason": "제목의 첫 낱말이 한자 한 글자가 아니다",
    }]


@pytest.mark.parametrize("reading", ["あした・あす", "あした゠あす"])
def test_word_reading_rejects_kana_punctuation(tmp_path, reading):
    line = f"明日 {reading} 내일"
    (tmp_path / "0001.md").write_text(f"## 明 밝을 명\n0001\n### 특\n{line}\n### 음\nめい・みょう\n")
    notes = read_notes(tmp_path)
    card, = notes.cards
    assert card.words == []
    assert card.readings == [("음", "めい", ""), ("음", "みょう", "")]
    assert notes.unreadable == [{
        "file": "0001.md", "line": 4, "end_line": 4, "text": line, "reason": "읽기가 없다",
    }]


@pytest.mark.parametrize(("surface", "reading", "readings", "expected"), [
    ("説明", "せつめい", {"明": [("음", "めい", ""), ("음", "みょう", "")]}, {1: "음독"}),
    ("手紙", "てがみ", {"手": [("훈", "て", "手")], "紙": [("훈", "かみ", "紙"), ("음", "し", "")]}, {0: "훈독"}),
    ("明け方", "あけがた", {"明": [("훈", "あける", "明ける")]}, {0: "훈독"}),
    ("明ける", "ける", {"明": [("훈", "ける", "明ける")]}, {}),
    ("明日", "あした", {"明": [("훈", "あける", "明ける"), ("훈", "あかり", "明かり"), ("음", "めい", "")]}, {}),
    ("話し合い", "はなしあい", {"話": [("훈", "はなす", "話す")], "合": [("훈", "あう", "合う")]}, {0: "훈독", 2: "훈독"}),
    ("学校", "がっこう", {"学": [("음", "がく", "")], "校": [("음", "こう", "")]}, {1: "음독"}),
    ("日日", "ひひひ", {"日": [("훈", "ひ", "日")]}, {}),
    ("日々", "ヒビ", {"日": [("훈", "ひ", "日")]}, {0: "훈독"}),
    ("日A", "ひあ", {"日": [("훈", "ひ", "日")]}, {}),
    ("日日", "ひA", {"日": [("훈", "ひ", "日")]}, {}),
    ("日", "ヒ", {"日": [("훈", "ひ", "日"), ("음", "ひ", "")]}, {}),
])
def test_reading_types(surface, reading, readings, expected):
    assert infer_reading_types(surface, reading, readings) == expected


def test_pos_names():
    assert pos_names(["n", "vs", "vt", "unc", "vs-s", "v1", "v5m", "?", "n-pref", "pref"]) == [
        "명사", "する동사", "타동사", "동사", "접두사",
    ]

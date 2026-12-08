from unicodedata import normalize

from yomori.importer.grammar_parse import (
    edit_grammar_line, grammar_files, parse_grammar, read_grammar, split_line,
)

TEXT = "앞줄\n## 조건\n〜次第 ~에 달려 있음, ~나름\n~にもまして ~보다 더\n\n〜まい\n### 작은 제목\n〜次第 다시\n"


def test_parse_lines_and_stray():
    note = parse_grammar("언어지식/문법/가.md", TEXT)
    assert [(l.theme, l.order, l.line, l.pattern, l.meaning) for l in note.lines] == [
        ("조건", 1, 3, "〜次第", "~에 달려 있음, ~나름"),
        ("조건", 2, 4, "〜にもまして", "~보다 더"),
    ]
    assert note.lines[1].raw == "~にもまして ~보다 더"
    assert [(s.line, s.reason) for s in note.stray] == [
        (1, "테마 제목 앞의 줄"), (6, "뜻이 없는 줄"), (7, "테마가 아닌 제목"), (8, "같은 문형이 두 번 있다"),
    ]
    assert note.stray[3].raw == "〜次第 다시"
    assert note.title == "가"
    assert note.file == "언어지식/문법/가.md"


def test_theme_changes_and_blank_lines_do_not_end_it():
    note = parse_grammar("언어지식/문법/가.md", "## 하나\n〜あ 뜻\n\n〜い 뜻\n## 둘\n〜う 뜻\n")
    assert [(l.theme, l.order, l.pattern) for l in note.lines] == [
        ("하나", 1, "〜あ"), ("하나", 2, "〜い"), ("둘", 3, "〜う"),
    ]


def test_split_line_normalizes_only_the_pattern_tilde():
    assert split_line("～にして ~라도 = ~さえ（〜できない）") == ("〜にして", "~라도 = ~さえ（〜できない）")
    assert split_line("∼とは ~라니") == ("〜とは", "~라니")
    assert split_line("〜まい") is None


def test_source_hash_follows_the_text():
    one = parse_grammar("언어지식/문법/가.md", "## 가\n〜あ 뜻\n")
    two = parse_grammar("언어지식/문법/가.md", "## 가\n〜あ 다른 뜻\n")
    assert one.source_hash != two.source_hash
    assert one.source_hash == parse_grammar("언어지식/문법/가.md", "## 가\n〜あ 뜻\n").source_hash


def test_edit_keeps_other_bytes():
    assert edit_grammar_line("~にもまして ~보다 더  ", "뜻", "~보다 한층 더") == "~にもまして ~보다 한층 더  "
    assert edit_grammar_line("〜なばならない ~해야 한다", "문형", "〜ねばならない") == "〜ねばならない ~해야 한다"
    assert edit_grammar_line("  〜べき　~하기 위해", "문형", "〜べく") == "  〜べく　~하기 위해"
    assert edit_grammar_line("〜まい", "뜻", "x") is None
    assert edit_grammar_line("〜まい ~하지 않겠다", "읽기", "x") is None


def test_files_nfd_bom_and_texts(tmp_path):
    folder = tmp_path / normalize("NFD", "언어지식") / normalize("NFD", "문법")
    folder.mkdir(parents=True)
    name = normalize("NFD", "테마별 문법 정리.md")
    (folder / name).write_bytes(b"\xef\xbb\xbf" + "## 가\n〜あ 뜻\n".encode())
    (folder / "x.txt").write_text("## 가\n〜い 뜻\n", encoding="utf-8")
    (folder / "옛것").mkdir()
    (folder / "옛것" / "y.md").write_text("## 가\n〜う 뜻\n", encoding="utf-8")
    (tmp_path / normalize("NFD", "언어지식") / "문제.md").write_text("## 가\n〜え 뜻\n", encoding="utf-8")

    files = grammar_files(tmp_path)
    assert [file for file, _ in files] == ["언어지식/문법/테마별 문법 정리.md"]
    assert files[0][1] == folder / name

    notes = read_grammar(tmp_path)
    assert [(note.file, note.title) for note in notes] == [("언어지식/문법/테마별 문법 정리.md", "테마별 문법 정리")]
    assert [(line.theme, line.pattern) for line in notes[0].lines] == [("가", "〜あ")]

    virtual = read_grammar(tmp_path, {"언어지식/문법/테마별 문법 정리.md": "## 나\n〜お 뜻\n"})
    assert [(line.theme, line.pattern) for line in virtual[0].lines] == [("나", "〜お")]


def test_no_folder_reads_nothing(tmp_path):
    assert grammar_files(tmp_path) == []
    assert read_grammar(tmp_path) == []
    (tmp_path / "언어지식").mkdir()
    assert read_grammar(tmp_path) == []

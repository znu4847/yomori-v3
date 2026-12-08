from pathlib import Path

import pytest
from sqlalchemy import select

from yomori.config import get_settings
from yomori.importer import tasks as tasks_module
from yomori.importer.run import ImportUnavailable, run_import
from yomori.jmdict.load import load
from yomori.kanjidic.load import load as load_kanji
from yomori.models import (
    Category, Kanji, KanjiReading, Memo, MemoLink, Run, Task, Word, WordCategory, WordGloss, WordKanji,
)

SAMPLE = Path(__file__).parent / "fixtures" / "sample-jmdict.json"
KANJI_SAMPLE = Path(__file__).parent / "fixtures" / "sample-kanjidic.json"


@pytest.fixture
def notes(tmp_path, monkeypatch):
    folder = tmp_path / "notes"
    folder.mkdir()
    monkeypatch.setenv("YOMORI_NOTES_DIR", str(folder))
    load(SAMPLE)
    load_kanji(KANJI_SAMPLE)
    return folder


def write(folder, file, contents):
    path = folder / file
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(contents, encoding="utf-8")


def test_initial_import_tasks_and_idempotence(session, notes):
    write(notes, "0001.md",
          "## 明 밝을 명\n0001\n### 특\n明日 アシタ 내일\n明日 めいにち 다음 날\n"
          "説明 せつめい 설명\n[[예시]]\n[[없는 메모]]\n### 음\nめい・みょう\n### 훈\n明ける あける\n")
    write(notes, "0002.md", "## 説 말씀 설\n0002\n### 음독\n説明 せつめい 해설\n### 음\nせつ\n")
    write(notes, "어휘/시간.md", "とっくに 벌써\n説明 せつめい 설명\n")
    write(notes, "어휘/기타.md", "勘案 かんあん 감안\n叩々叩 たたた 두드리다\n")
    write(notes, "_분류.md", "시간\n도구\n")
    write(notes, "notes/예시.md", "메모 원본\n")

    run = run_import(session, get_settings())
    words = {str(word): word for word in session.scalars(select(Word))}
    explanation = words["説明 せつめい"]
    today = words["明日 アシタ"]
    mismatch = words["明日 めいにち"]
    knock = words["叩々叩 たたた"]
    kanan = words["勘案 かんあん"]
    assert today.pos == "명사, 부사" and not today.needs_review
    assert mismatch.pos is None and mismatch.review_note == "사전의 읽기: あした, あす, みょうにち"
    assert kanan.pos == "명사, する동사, 타동사" and kanan.source == "어휘 노트"
    assert not explanation.needs_review and explanation.pos is None and explanation.source == "책"
    assert all(not word.agent_done and word.source_hash for word in words.values())
    assert [(g.position, g.gloss, g.written_by) for g in session.scalars(
        select(WordGloss).where(WordGloss.word_id == explanation.id).order_by(WordGloss.position)
    )] == [(1, "설명", "옮겨 적음"), (2, "해설", "옮겨 적음")]

    kanji = {row.char: row for row in session.scalars(select(Kanji))}
    assert (kanji["明"].status, kanji["明"].book_id, kanji["明"].meaning) == ("등록", "0001", "밝을 명")
    assert {char for char, row in kanji.items() if row.status == "임시"} == {"日", "勘", "案", "叩"}
    assert [(row.kind, row.reading, row.surface) for row in session.scalars(
        select(KanjiReading).where(KanjiReading.kanji_id == kanji["明"].id).order_by(KanjiReading.id)
    )] == [("음", "めい", ""), ("음", "みょう", ""), ("훈", "あける", "明ける")]
    links = list(session.scalars(select(WordKanji).order_by(WordKanji.position)))
    assert [(row.kanji.char, row.reading_type, row.card_order) for row in links if row.word_id == explanation.id] == [
        ("説", "음독", 1), ("明", "특", 3),
    ]
    assert [(row.kanji.char, row.position) for row in links if row.word_id == knock.id] == [("叩", 1), ("叩", 3)]
    category_link, = session.scalars(select(WordCategory).where(WordCategory.word_id == explanation.id))
    assert (category_link.category.name, category_link.assigned_by) == ("시간", "나")
    assert {c.name for c in session.scalars(select(Category))} == {"시간", "기타", "도구"}
    memo_link, = session.scalars(select(MemoLink))
    assert (memo_link.memo.slug, memo_link.memo.original, memo_link.kanji.char, memo_link.linked_by) == (
        "예시", "메모 원본\n", "明", "카드 링크",
    )

    tasks = list(session.scalars(select(Task).order_by(Task.id)))
    assert all(task.status == "대기" and task.origin == "넣기" and task.run_id == run.id for task in tasks)
    # 카드와 어휘 노트 여러 장을 한 작업에 묶는다. 단어마다 자기 카드를 가리킨다.
    check, = [task for task in tasks if task.kind == "check_words"]
    later = words["とっくに とっくに"]
    assert check.target == {"kanji": ["明"], "word": [today.id, mismatch.id, explanation.id, kanan.id, knock.id, later.id]}
    assert check.input["cards"] == [
        {"card": 1, "kanji": {"char": "明", "meaning": "밝을 명"}},
        {"card": 2, "kanji": None, "note": "기타"},
        {"card": 3, "kanji": None, "note": "시간"},
    ]
    assert check.input["words"][:3] == [
        {"ref": 1, "card": 1, "surface": "明日", "reading": "アシタ", "glosses": ["내일"],
         "in_dict": True, "dict_en": ["tomorrow"]},
        {"ref": 2, "card": 1, "surface": "明日", "reading": "めいにち", "glosses": ["다음 날"],
         "in_dict": True, "dict_en": ["tomorrow"]},
        {"ref": 3, "card": 1, "surface": "説明", "reading": "せつめい", "glosses": ["설명", "해설"],
         "in_dict": False, "dict_en": []},
    ]
    assert [(row["ref"], row["card"], row["surface"]) for row in check.input["words"][3:]] == [
        (4, 2, "勘案"), (5, 2, "叩々叩"), (6, 3, "とっくに"),
    ]
    assert check.input["words"][3]["dict_en"] == ["taking into consideration", "giving consideration (to)"]
    merge, = [task for task in tasks if task.kind == "merge_glosses"]
    assert merge.target == {"word": [explanation.id]}
    assert merge.input == {
        "word": {"surface": "説明", "reading": "せつめい"},
        "sources": [
            {"card": "明", "glosses": ["설명"]}, {"card": "説", "glosses": ["해설"]},
            {"card": "어휘/시간", "glosses": ["설명"]},
        ],
    }
    # 임시 한자는 한자 사전의 음과 훈으로 정한다. 사전의 것은 단어장에 저장하지 않는다.
    assert [(row.kanji.char, row.reading_type) for row in links if row.word_id == kanan.id] == [
        ("勘", "음독"), ("案", "음독"),
    ]
    assert [(row.kanji.char, row.reading_type) for row in links if row.word_id == mismatch.id] == [
        ("明", "특"), ("日", "음독"),
    ]
    assert list(session.scalars(select(KanjiReading).where(KanjiReading.kanji_id == kanji["日"].id))) == []
    # 정하지 못한 단어만, 여럿을 묶어 한 작업으로 올린다.
    reading, = [task for task in tasks if task.kind == "reading_type"]
    assert reading.target == {"word": [today.id, knock.id]}
    assert reading.input == {"words": [
        {"ref": 1, "surface": "明日", "reading": "アシタ", "kanji": [
            {"char": "明", "on": ["めい", "みょう"], "kun": ["あける"]}, {"char": "日", "on": [], "kun": []},
        ]},
        {"ref": 2, "surface": "叩々叩", "reading": "たたた", "kanji": [{"char": "叩", "on": [], "kun": []}] * 2},
    ]}
    meaning, = [task for task in tasks if task.kind == "kanji_meaning"]
    assert meaning.target == {"kanji": ["日", "勘", "案", "叩"]}
    assert meaning.input["kanji"][0] == {"char": "日", "korean": ["일"], "words": [
        {"surface": "明日", "reading": "アシタ", "glosses": ["내일"]},
        {"surface": "明日", "reading": "めいにち", "glosses": ["다음 날"]},
    ]}
    assert meaning.input["kanji"][3] == {"char": "叩", "korean": ["고"], "words": [
        {"surface": "叩々叩", "reading": "たたた", "glosses": ["두드리다"]},
    ]}
    assert (run.created, run.updated, run.skipped, run.finished_at) == (16, 0, 0, None)
    assert run.report["counts"]["kanji"] == {"created": 6, "updated": 0, "skipped": 0}
    assert run.report["tasks"] == {
        "check_words": 1, "reading_type": 1, "merge_glosses": 1, "kanji_meaning": 1, "categorize": 1, "memo": 1, "relate": 1,
        "example": 1, "check_grammar": 0, "grammar_detail": 0, "grammar_example": 0, "check_grammar_example": 0,
    }
    # 같은 어휘 노트의 단어는 카테고리가 같아 후보가 된다. 뒤에 들어온 단어의 후보에만 앞의 단어가 든다.
    relate, = [task for task in tasks if task.kind == "relate"]
    assert relate.target == {"word": [knock.id, words["とっくに とっくに"].id]}
    assert [(row["ref"], row["surface"], [c["surface"] for c in row["candidates"]]) for row in relate.input["words"]] == [
        (1, "叩々叩", ["勘案"]), (2, "とっくに", ["説明"]),
    ]
    assert run.report["provisional_kanji"] == ["日", "勘", "案", "叩"]
    assert run.report["missing_memos"] == [{"file": "0001.md", "line": 8, "name": "없는 메모"}]
    assert run.report["needs_review"] == [{
        "kind": "word", "id": mismatch.id, "label": str(mismatch), "note": mismatch.review_note,
    }]

    again = run_import(session, get_settings())
    assert (again.created, again.updated, again.skipped) == (0, 0, 12)
    assert again.finished_at is not None and run.finished_at is None
    assert again.report["missing_memos"] == run.report["missing_memos"]
    assert list(session.scalars(select(Task).order_by(Task.id))) == tasks


def test_changed_card_preserves_edits_and_removed_words(session, notes):
    write(notes, "0001.md",
          "## 明 밝을 명\n0001\n[[예시]]\n### 음독\n明日 あした 내일, 명일\n明かり あかり 불빛\n"
          "### 음\nめい・みょう\n")
    write(notes, "0002.md", "## 手 손 수\n0002\n### 훈독\n手 て 손\n")
    first = run_import(session, get_settings())
    card = session.scalar(select(Kanji).where(Kanji.char == "明"))
    untouched = session.scalar(select(Kanji).where(Kanji.char == "手")).updated_at
    word = session.scalar(select(Word).where(Word.surface == "明日"))
    word.edited = True
    word.pos = "내 품사"
    card.edited = True
    reading = session.scalar(select(KanjiReading).where(KanjiReading.reading == "めい"))
    reading.edited = True
    links = list(session.scalars(select(WordKanji).where(WordKanji.kanji_id == card.id)))
    kept = next(row for row in links if row.word_id == word.id)
    gone = next(row for row in links if row.word_id != word.id)
    kept.edited = True
    gloss = session.scalar(select(WordGloss).where(WordGloss.word_id == word.id, WordGloss.gloss == "명일"))
    gloss.edited = True
    gloss.gloss = "명일(내 뜻)"
    old_tasks = {task.id: task.kind for task in session.scalars(select(Task))}
    check = next(task for task in session.scalars(select(Task)) if "明" in task.target.get("kanji", []))
    check.status = "진행 중"
    session.commit()

    write(notes, "0001.md", "## 明 빛날 명\n0003\n[[예시]]\n### 특\n明日 あした 명일, 다음 날\n### 음\nミン\n")
    second = run_import(session, get_settings())
    assert (second.created, second.updated, second.skipped) == (0, 2, 2)
    assert (card.book_id, card.meaning, word.pos) == ("0001", "밝을 명", "내 품사")
    assert (kept.reading_type, kept.card_order, gone.card_order) == ("음독", 1, None)
    assert session.scalar(select(Kanji).where(Kanji.char == "手")).updated_at == untouched
    assert session.get(Word, gone.word_id) is not None and second.report["gone"] == [
        {"kanji": "明", "word": "明かり あかり"},
    ]
    assert {(row.kind, row.reading) for row in session.scalars(select(KanjiReading))} == {
        ("음", "めい"), ("음", "ミン"),
    }
    assert [(g.id, g.gloss, g.position) for g in session.scalars(
        select(WordGloss).where(WordGloss.word_id == word.id).order_by(WordGloss.position)
    )][0] == (gloss.id, "명일(내 뜻)", 1)
    assert [g.gloss for g in session.scalars(
        select(WordGloss).where(WordGloss.word_id == word.id).order_by(WordGloss.position)
    )] == ["명일(내 뜻)", "다음 날"]
    assert {item["kind"] for item in second.report["kept_edited"]} == {
        "kanji", "kanji_reading", "word", "word_gloss", "word_kanji",
    }
    assert first.finished_at is None and check.status == "진행 중"
    new_check, = session.scalars(select(Task).where(Task.run_id == second.id))
    assert new_check.id not in old_tasks and new_check.input["words"][0]["glosses"] == ["명일(내 뜻)", "다음 날"]

    write(notes, "notes/예시.md", "늦게 추가한 메모\n")
    third = run_import(session, get_settings())
    link, = session.scalars(select(MemoLink))
    assert link.kanji_id == card.id and third.report["missing_memos"] == []
    assert (third.created, third.updated, third.skipped) == (1, 0, 4)
    memo = link.memo
    memo.edited, memo.body, memo.kind, memo.additions = True, "손본 내용", "설명", ["보충"]
    session.commit()
    write(notes, "notes/예시.md", "바뀐 원본\n")
    fourth = run_import(session, get_settings())
    assert (memo.original, memo.body, memo.kind, memo.additions) == ("바뀐 원본\n", "손본 내용", "설명", ["보충"])
    assert fourth.report["kept_edited"] == [{
        "kind": "memo", "label": "예시", "note": "원본이 바뀌었다. 정리본은 다시 만들지 않는다",
    }]

    (notes / "notes/예시.md").unlink()
    session.delete(link)
    session.commit()
    fifth = run_import(session, get_settings())
    assert fifth.report["missing_memos"] == [{"file": "0001.md", "line": 3, "name": "예시"}]
    restored, = session.scalars(select(MemoLink))
    assert (restored.memo_id, restored.kanji_id) == (memo.id, card.id)


def test_promote_and_replace_pending_tasks(session, notes):
    write(notes, "어휘/동작.md", "叩く たたく 두드리다\n")
    first = run_import(session, get_settings())
    char, = session.scalars(select(Kanji))
    word, = session.scalars(select(Word))
    link, = session.scalars(select(WordKanji))
    meaning, = session.scalars(select(Task).where(Task.kind == "kanji_meaning"))
    check, = session.scalars(select(Task).where(Task.kind == "check_words"))
    meaning_id, check_id, link_id = meaning.id, check.id, link.id
    char.edited = True
    char.meaning = "내가 쓴 뜻"
    session.commit()

    write(notes, "0001.md", "## 叩 두드릴 고\n0001\n### 훈독\n叩く たたく 두드리다\n")
    write(notes, "어휘/동작.md", "叩く たたく 두드리다\nとっくに 벌써\n")
    second = run_import(session, get_settings())
    assert second.report["promoted_kanji"] == ["叩"]
    assert (char.status, char.book_id, char.meaning) == ("등록", "0001", "내가 쓴 뜻")
    assert second.report["kept_edited"][0]["kind"] == "kanji"
    assert (link.id, link.reading_type, link.card_order) == (link_id, "훈독", 1)
    assert word.source == "책"
    assert session.get(Task, meaning_id) is None and session.get(Task, check_id) is None
    assert first.finished_at is not None and second.finished_at is None


def test_unavailable_and_failed_run_are_distinct(session, notes):
    settings = get_settings()
    settings.dictionary_path.unlink()
    with pytest.raises(ImportUnavailable):
        run_import(session, settings)
    assert list(session.scalars(select(Run))) == []
    load(SAMPLE)
    write(notes, "_분류.md", "도구\n")
    settings.dictionary_path.write_text("사전 파일 오류")
    write(notes, "어휘/시간.md", "とっくに 벌써\n")
    from sqlalchemy.exc import DatabaseError

    with pytest.raises(DatabaseError):
        run_import(session, settings)
    run, = session.scalars(select(Run))
    assert "file is not a database" in run.report["error"]
    assert list(run.report) == ["error"]
    assert run.finished_at is None
    for model in (Category, Memo, Kanji, Word, Task):
        assert session.scalars(select(model)).first() is None


def test_replacement_finishes_old_run_and_categories_respect_edits(session, notes):
    write(notes, "어휘/시간.md", "とっくに 벌써\n")
    write(notes, "어휘/기타.md", "とっくに 벌써\n")
    first = run_import(session, get_settings())
    first_task, = session.scalars(select(Task).where(Task.kind == "check_words"))
    first_task_id = first_task.id
    links = {link.category.name: link for link in session.scalars(select(WordCategory))}
    for link in links.values():
        link.assigned_by = "에이전트"
    links["기타"].edited = True
    session.commit()

    write(notes, "어휘/기타.md", "とっくに 진작에\n")
    write(notes, "어휘/시간.md", "とっくに 진작에\n")
    second = run_import(session, get_settings())
    assert first.finished_at is not None and second.finished_at is None
    assert session.get(Task, first_task_id) is None
    new_task, = session.scalars(select(Task).where(Task.kind == "check_words"))
    assert new_task.run_id == second.id
    assert new_task.input["words"][0]["glosses"] == ["진작에"]
    assert links["시간"].assigned_by == "나"
    assert links["기타"].assigned_by == "에이전트"


def test_vocabulary_review_and_report_use_note_names(session, notes):
    write(notes, "어휘/시간.md", " すぐ 바로 \n明日 あした・あす 내일\n")
    first = run_import(session, get_settings())
    assert first.report["fixed"] == [{
        "file": "어휘/시간.md", "line": 1, "text": " すぐ 바로 ", "fix": "앞뒤 공백",
    }]
    assert first.report["unreadable"] == [{
        "file": "어휘/시간.md", "line": 2, "end_line": 2,
        "text": "明日 あした・あす 내일", "reason": "읽기가 없다",
    }]
    assert session.scalars(select(Task).where(Task.kind == "check_words")).one().input["cards"] == [
        {"card": 1, "kanji": None, "note": "시간"},
    ]

    write(notes, "어휘/시간.md", "すぐ 바로\nすぐ 바로\n")
    second = run_import(session, get_settings())
    assert second.report["counts"]["word"]["updated"] == 1
    word, = session.scalars(select(Word))
    assert word.needs_review and word.review_note == "같은 어휘 노트(시간)에 두 번 적혀 있다"


def test_same_gloss_on_another_card_only_updates_its_link(session, notes):
    write(notes, "0001.md", "## 明 밝을 명\n0001\n### 특\n明日 あした 내일\n")
    run_import(session, get_settings())
    word, = session.scalars(select(Word))
    gloss, = session.scalars(select(WordGloss))
    gloss_id = gloss.id

    write(notes, "0002.md", "## 日 날 일\n0002\n### 훈독\n日 ひ 날\n明日 あした 내일\n")
    second = run_import(session, get_settings())
    assert second.report["counts"]["word"] == {"created": 1, "updated": 0, "skipped": 1}
    check, = session.scalars(select(Task).where(Task.run_id == second.id, Task.kind == "check_words"))
    assert [item["surface"] for item in check.input["words"]] == ["日"]
    assert session.get(WordGloss, gloss_id).word_id == word.id
    link = session.scalar(select(WordKanji).where(WordKanji.word_id == word.id, WordKanji.position == 2))
    assert (link.kanji.char, link.reading_type, link.card_order) == ("日", "훈독", 2)

    write(notes, "0001.md", "## 明 밝을 명\n0001\n### 특\n明日 あした 내일\n明日 あした 내일\n")
    third = run_import(session, get_settings())
    assert third.report["counts"]["word"]["updated"] == 1
    assert word.needs_review and word.review_note == "같은 카드(明)에 두 번 적혀 있다"


def test_existing_word_gets_only_missing_kanji_links(session, notes):
    word = Word(surface="明々明日", reading="あした", source="화면 입력")
    existing = WordKanji(word=word, kanji=Kanji(char="明", status="등록"), position=1,
                         reading_type="특", edited=True)
    session.add(existing)
    session.commit()
    write(notes, "어휘/시간.md", "明々明日 あした 내일\n")

    run = run_import(session, get_settings())
    assert run.report["counts"]["word"] == {"created": 0, "updated": 1, "skipped": 0}
    assert run.report["provisional_kanji"] == ["日"]
    links = list(session.scalars(select(WordKanji).order_by(WordKanji.position)))
    assert links[0] == existing and existing.edited
    assert [(link.kanji.char, link.position, link.reading_type) for link in links] == [
        ("明", 1, "특"), ("明", 3, "모름"), ("日", 4, "모름"),
    ]
    reading, = session.scalars(select(Task).where(Task.kind == "reading_type"))
    assert reading.target == {"word": [word.id]}


def test_pending_check_keeps_other_words_when_one_changes(session, notes):
    write(notes, "어휘/시간.md", "すぐ 바로\nもう 벌써\n")
    first = run_import(session, get_settings())
    old_check, = session.scalars(select(Task).where(Task.kind == "check_words"))
    kept = old_check.input["words"][1]

    write(notes, "어휘/시간.md", "すぐ 곧\nもう 벌써\n")
    second = run_import(session, get_settings())
    check, = session.scalars(select(Task).where(Task.kind == "check_words", Task.status == "대기"))
    ids = dict(session.execute(select(Word.surface, Word.id)).all())
    assert check.input["words"][0] == {**kept, "ref": 1}
    assert check.input["words"][1]["glosses"] == ["곧"]
    assert [(row["ref"], row["surface"]) for row in check.input["words"]] == [(1, "もう"), (2, "すぐ")]
    assert check.target == {"word": [ids["もう"], ids["すぐ"]]}
    # 첫 넣기에는 바뀌지 않은 もう의 categorize와 relate가 남아 있어 닫히지 않는다. 후보로 든 すぐ의 뜻은 새로 적힌다.
    relate, = session.scalars(select(Task).where(
        Task.status == "대기", Task.run_id == first.id, Task.kind == "relate",
    ))
    assert relate.input["words"][0]["candidates"][0]["glosses"] == ["곧"]
    assert check.run_id == second.id and first.finished_at is None


def test_pending_check_moves_word_to_its_new_source(session, notes):
    write(notes, "어휘/시간.md", "明日 あした 내일\nもう 벌써\n")
    first = run_import(session, get_settings())
    word = session.scalar(select(Word).where(Word.surface == "明日"))
    write(notes, "어휘/시간.md", "もう 벌써\n")
    write(notes, "0001.md", "## 明 밝을 명\n0001\n### 특\n明日 あした 이튿날\n")

    second = run_import(session, get_settings())
    checks = list(session.scalars(select(Task).where(Task.kind == "check_words", Task.status == "대기")))
    moved, = [task for task in checks if word.id in task.target["word"]]
    kept, = [task for task in checks if task.input["cards"] == [{"card": 1, "kanji": None, "note": "시간"}]]
    assert moved.run_id == second.id and moved.target == {"kanji": ["明"], "word": [word.id]}
    assert kept.run_id == first.id and first.finished_at is None
    assert [(row["ref"], row["surface"]) for row in kept.input["words"]] == [(1, "もう")]
    assert kept.target == {"word": [session.scalar(select(Word.id).where(Word.surface == "もう"))]}


def test_pending_merge_is_removed_when_sources_agree(session, notes):
    write(notes, "0001.md", "## 明 밝을 명\n0001\n### 특\n明日 あした 내일\n")
    write(notes, "0002.md", "## 日 날 일\n0002\n### 특\n明日 あした 명일\n")
    run_import(session, get_settings())
    pending_merge = select(Task).where(Task.kind == "merge_glosses", Task.status == "대기")
    assert session.scalars(pending_merge).one()

    write(notes, "0002.md", "## 日 날 일\n0002\n### 특\n明日 あした 내일\n")
    run_import(session, get_settings())
    assert session.scalars(pending_merge).first() is None


@pytest.mark.parametrize("check_status", [None, "끝남", "진행 중"])
def test_pending_reading_type_is_removed_when_cards_resolve_links(session, notes, check_status):
    write(notes, "어휘/시간.md", "明日 あした 내일\n")
    first = run_import(session, get_settings())
    pending_reading = select(Task).where(Task.kind == "reading_type", Task.status == "대기")
    assert session.scalars(pending_reading).one()
    write(notes, "0001.md", "## 明 밝을 명\n0001\n### 특\n明日 あした 내일\n")
    if check_status is not None:
        write(notes, "0002.md", "## 日 날 일\n0002\n")
        run_import(session, get_settings())
        assert session.scalars(pending_reading).one()
        for check in session.scalars(select(Task).where(Task.kind.in_(["check_words", "categorize"]))):
            check.status = check_status
        session.commit()
    write(notes, "0002.md", "## 日 날 일\n0002\n### 특\n明日 あした 내일\n")

    last = run_import(session, get_settings())
    assert [link.reading_type for link in session.scalars(select(WordKanji))] == ["특", "특"]
    assert session.scalars(pending_reading).first() is None
    assert first.finished_at is not None
    word, = session.scalars(select(Word))
    assert word.agent_done == (check_status == "끝남")
    if check_status is not None:
        assert last.report["counts"]["word"] == {"created": 0, "updated": 0, "skipped": 1}
        assert last.report["promoted_kanji"] == []
        assert not any(last.report["tasks"].values())


def card_notes(notes, count):
    # 어휘 노트 count개. 노트마다 단어 하나.
    words = ["すぐ 바로", "もう 벌써", "とっくに 벌써", "勘案 かんあん 감안", "説明 せつめい 설명", "明日 あした 내일", "叩く たたく 두드리다"]
    for index in range(count):
        write(notes, f"어휘/노트{index + 1}.md", words[index] + "\n")


def pending_checks(session):
    return list(session.scalars(select(Task).where(Task.kind == "check_words", Task.status == "대기").order_by(Task.id)))


def test_check_words_batches_cards(session, notes, monkeypatch):
    monkeypatch.setattr(tasks_module, "CHECK_WORDS_BATCH", 3)
    card_notes(notes, 7)
    run = run_import(session, get_settings())
    checks = pending_checks(session)
    assert [[card["note"] for card in task.input["cards"]] for task in checks] == [
        ["노트1", "노트2", "노트3"], ["노트4", "노트5", "노트6"], ["노트7"],
    ]
    assert run.report["tasks"]["check_words"] == 3
    assert [[(row["ref"], row["card"]) for row in task.input["words"]] for task in checks] == [
        [(1, 1), (2, 2), (3, 3)], [(1, 1), (2, 2), (3, 3)], [(1, 1)],
    ]
    assert all("kanji" not in task.target and len(task.target["word"]) == len(task.input["words"]) for task in checks)


def test_a_changed_card_in_a_pending_batch_moves_out_alone(session, notes, monkeypatch):
    monkeypatch.setattr(tasks_module, "CHECK_WORDS_BATCH", 3)
    card_notes(notes, 7)
    first_run = run_import(session, get_settings())
    first, second, third = pending_checks(session)
    # 노트5에 단어를 하나 더한다. 노트5만 그 묶음에서 꺼내 앞의 줄 뒤에 새 줄을 잇는다.
    # 함께 묶였던 노트4, 노트6은 그 작업과 그 실행 기록에 남는다.
    write(notes, "어휘/노트5.md", "説明 せつめい 설명\nもはや 이미\n")
    later = run_import(session, get_settings())
    checks = pending_checks(session)
    assert [task.id for task in checks[:3]] == [first.id, second.id, third.id]
    moved, = checks[3:]
    assert later.report["tasks"]["check_words"] == 1 and moved.run_id == later.id
    assert second.run_id == first_run.id and first_run.finished_at is None
    ids = dict(session.execute(select(Word.surface, Word.id)).all())
    assert second.input["cards"] == [{"card": 1, "kanji": None, "note": "노트4"}, {"card": 2, "kanji": None, "note": "노트6"}]
    assert [(row["ref"], row["card"], row["surface"]) for row in second.input["words"]] == [(1, 1, "勘案"), (2, 2, "明日")]
    assert second.target == {"word": [ids["勘案"], ids["明日"]]}
    assert moved.input["cards"] == [{"card": 1, "kanji": None, "note": "노트5"}]
    assert [(row["ref"], row["card"], row["surface"]) for row in moved.input["words"]] == [(1, 1, "説明"), (2, 1, "もはや")]
    assert moved.target == {"word": [ids["説明"], ids["もはや"]]}


def test_a_card_split_over_two_pending_tasks_comes_together(session, notes, monkeypatch):
    monkeypatch.setattr(tasks_module, "CHECK_WORDS_BATCH", 3)
    write(notes, "어휘/시간.md", "すぐ 바로\n")
    write(notes, "어휘/기타.md", "もう 벌써\n")
    run_import(session, get_settings())
    batch, = pending_checks(session)
    # 받아 간 사이에 시간에 단어가 더해져 시간이 두 작업에 나뉘었다. 받아 간 작업이 대기로 돌아왔다.
    batch.status = "진행 중"
    session.commit()
    write(notes, "어휘/시간.md", "すぐ 바로\nとっくに 벌써\n")
    run_import(session, get_settings())
    assert len(pending_checks(session)) == 1
    batch.status = "대기"
    session.commit()
    assert len(pending_checks(session)) == 2
    write(notes, "어휘/시간.md", "すぐ 바로\nとっくに 벌써\nもはや 이미\n")
    run_import(session, get_settings())
    checks = pending_checks(session)
    assert [[card["note"] for card in task.input["cards"]] for task in checks] == [["기타"], ["시간"]]
    assert [row["surface"] for row in checks[1].input["words"]] == ["すぐ", "とっくに", "もはや"]


def test_a_claimed_batch_is_left_alone(session, notes, monkeypatch):
    monkeypatch.setattr(tasks_module, "CHECK_WORDS_BATCH", 3)
    write(notes, "어휘/시간.md", "すぐ 바로\n")
    write(notes, "어휘/기타.md", "もう 벌써\n")
    run_import(session, get_settings())
    batch, = pending_checks(session)
    before = (batch.input, batch.target)
    batch.status = "진행 중"
    session.commit()
    write(notes, "어휘/시간.md", "すぐ 바로\nとっくに 벌써\n")
    run_import(session, get_settings())
    assert (batch.status, batch.input, batch.target) == ("진행 중", *before)
    fresh, = pending_checks(session)
    assert fresh.input["cards"] == [{"card": 1, "kanji": None, "note": "시간"}]
    assert [row["surface"] for row in fresh.input["words"]] == ["とっくに"]


def test_pruning_a_batch_drops_cards_left_without_words(session, notes):
    write(notes, "0001.md", "## 明 밝을 명\n0001\n### 특\n明日 あした 내일\n")
    write(notes, "어휘/시간.md", "もう 벌써\n")
    run_import(session, get_settings())
    check, = pending_checks(session)
    assert [card["card"] for card in check.input["cards"]] == [1, 2]
    tomorrow = session.scalar(select(Word.id).where(Word.surface == "明日"))
    assert tasks_module.prune_words(check, {tomorrow})
    assert check.input["cards"] == [{"card": 1, "kanji": None, "note": "시간"}]
    assert [(row["ref"], row["card"], row["surface"]) for row in check.input["words"]] == [(1, 1, "もう")]
    assert check.target == {"word": [session.scalar(select(Word.id).where(Word.surface == "もう"))]}


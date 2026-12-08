"""고칠 후보: 검사가 후보를 남기고, 고침과 맞음이 닫고, 고친 노트가 다시 들어와도 조용하다."""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from test_admin import BACKEND_OPTIONS
from test_import_run import notes, write  # noqa: F401
from test_sync_tool import tool as sync_tool
from yomori import notefix, review
from yomori.config import get_settings
from yomori.importer.run import run_import
from yomori.main import create_app
from yomori.models import (
    Category, Fix, Kanji, Memo, MemoLink, Task, Word, WordCategory, WordGloss, WordKanji, WordRelation,
)

CARD_AN = "## 案 책상 안\n0001\n### 음독\n勘案 かんなん 감안\n提案 ていあん 재안\n### 음\nあん\n"
CARD_AN_MORE = CARD_AN.replace("### 음\n", "明日 めいにち\n### 음\n")
CARD_KAN = "## 勘 헤아릴 감\n0002\n### 음독\n勘案 かんなん 감안, 고려\n### 음\nかん\n"


@pytest.fixture
def client(session):
    with TestClient(create_app(), backend_options=BACKEND_OPTIONS) as client:
        yield client


def word(session, surface, reading):
    session.expire_all()
    return session.scalar(select(Word).where(Word.surface == surface, Word.reading == reading))


def glosses(session, item):
    return list(session.scalars(
        select(WordGloss.gloss).where(WordGloss.word_id == item.id).order_by(WordGloss.position)
    ))


def open_fixes(session, item):
    return [(f.field, f.current, f.suggestion, f.found_by) for f in review.fixes_of(session, item, only_open=True)]


def apply_to_notes(folder, client):
    """Mac의 명령이 하는 일을 그 명령의 코드로 한다. 서버가 준 목록을 맞춰 보고, 파일을 쓰고, 결과를 알린다."""
    items = client.get("/api/fixes/pending").json()["items"]
    outcomes, changed = sync_tool.plan(items, sync_tool.vault_files(str(folder)))
    for note in changed:
        note.check()
        with open(note.path, "wb") as handle:
            handle.write(note.data())
    results = [
        {"id": outcome["item"]["id"], "applied": outcome["state"] != "failed", "reason": outcome["reason"]}
        for outcome in outcomes
    ]
    assert client.post("/api/fixes/applied", json={"results": results}).status_code == 200
    return [outcome["state"] for outcome in outcomes]


def task_rows(session):
    return {task.id: (task.status, str(task.target), str(task.input)) for task in session.scalars(select(Task))}


def reimport(session):
    """다시 넣고 (만든 수, 고친 수, 달라진 작업의 수, 새 후보의 수)를 돌려준다. 지우고 다시 올린 작업도 센다."""
    session.expire_all()
    tasks = task_rows(session)
    fixes = session.scalar(select(func.count()).select_from(Fix))
    run = run_import(session, get_settings())
    session.expire_all()
    after = task_rows(session)
    changed = {task_id for task_id in {*tasks, *after} if tasks.get(task_id) != after.get(task_id)}
    return run.created, run.updated, len(changed), session.scalar(select(func.count()).select_from(Fix)) - fixes


def test_code_checks_leave_candidates_and_values_stay(session, notes):
    write(notes, "0001.md", CARD_AN_MORE)
    write(notes, "0003.md", "## 明\n0003\n### 훈독\n明日 あした 내일\n### 음\nめい\n")
    run_import(session, get_settings())

    wrong = word(session, "勘案", "かんなん")
    # 사전의 읽기가 하나뿐이면 제안으로 적는다. 값은 고치지 않는다.
    assert open_fixes(session, wrong) == [("읽기", "かんなん", "かんあん", "코드")]
    assert (wrong.needs_review, wrong.review_note) == (True, "사전의 읽기: かんあん")
    several = word(session, "明日", "めいにち")
    assert open_fixes(session, several) == [
        ("그 밖", None, None, "코드"), ("뜻", "", None, "코드"), ("읽기", "めいにち", None, "코드"),
    ]
    assert several.review_note == "카드의 한자(案)가 표기에 없다 / 뜻이 없다 / 사전의 읽기: あした, あす, みょうにち"
    kanji = session.scalar(select(Kanji).where(Kanji.char == "明"))
    assert open_fixes(session, kanji) == [("뜻", "", None, "코드")] and kanji.review_note == "제목에 뜻이 없다"
    # 같은 폴더로 다시 넣어도 후보가 늘지 않는다.
    assert reimport(session) == (0, 0, 0, 0)


def test_misplaced_lines_are_only_shown(session, notes, client):
    write(notes, "0001.md", "## 案 책상 안\n0001\n### 음독\n案 つくえ 책상\n案内 あんない 안내\n### 음\nあん\n### 훈\n案 つくえ\n")
    run_import(session, get_settings())
    desk = word(session, "案", "つくえ")
    fix, = review.fixes_of(session, desk, only_open=True)
    assert (fix.field, fix.current, fix.suggestion, fix.found_by) == ("줄", "음독", "훈독", "코드")
    assert fix.reason == "案 카드의 음독 아래에 적혀 있다. 카드의 음과 훈으로 보면 훈독이다"
    assert open_fixes(session, word(session, "案内", "あんない")) == []
    shown = client.get(f"/api/words/{desk.id}").json()["fixes"]
    assert [(item["field"], item["fixable"]) for item in shown] == [("줄", False)]
    # 줄 옮기기는 고치지 않는다. 맞음으로 닫으면 다시 올라오지 않는다.
    assert client.post(f"/api/fixes/{fix.id}/apply", json={"value": "훈독"}).status_code == 409
    assert client.post(f"/api/fixes/{fix.id}/confirm").json() == {"id": fix.id, "status": "맞음", "needs_review": False}
    assert reimport(session) == (0, 0, 0, 0)
    assert not word(session, "案", "つくえ").needs_review
    # 노트에서 줄을 옮기면 열려 있던 후보가 사라진다.
    write(notes, "0002.md", "## 勘 헤아릴 감\n0002\n### 훈독\n勘 かん 감\n### 음\nかん\n")
    run_import(session, get_settings())
    assert [f.field for f in review.fixes_of(session, word(session, "勘", "かん"), only_open=True)] == ["줄"]
    write(notes, "0002.md", "## 勘 헤아릴 감\n0002\n### 음독\n勘 かん 감\n### 음\nかん\n")
    run_import(session, get_settings())
    moved = word(session, "勘", "かん")
    assert review.fixes_of(session, moved) == [] and not moved.needs_review


def test_fix_reading_then_notes_come_back_quietly(session, notes, client):
    write(notes, "0001.md", CARD_AN)
    write(notes, "0002.md", CARD_KAN)
    run_import(session, get_settings())
    target = word(session, "勘案", "かんなん")
    word_id = target.id
    fix, = review.fixes_of(session, target, only_open=True)
    listed = client.get("/api/fixes").json()["items"]
    assert [(item["id"], item["word"], item["current"], item["suggestion"], item["fixable"]) for item in listed] == [
        (fix.id, {"id": word_id, "surface": "勘案", "reading": "かんなん"}, "かんなん", "かんあん", True),
    ]

    for value, status in (("", 400), ("  ", 400), ("カンアン!", 400), ("かんなん", 400), (None, 400)):
        assert client.post(f"/api/fixes/{fix.id}/apply", json={"value": value}).status_code == status
    assert client.post("/api/fixes/999/apply", json={"value": "かんあん"}).status_code == 404
    result = client.post(f"/api/fixes/{fix.id}/apply", json={"value": " かんあん "}).json()
    assert result == {
        "id": fix.id, "status": "고침", "kind": "word", "word_id": word_id, "merged": False,
        "note_status": "대기", "note_reason": None, "needs_review": False,
    }
    # 데이터베이스는 바로 고쳐진다. 단어는 그대로이고 품사가 사전에서 채워진다.
    fixed = word(session, "勘案", "かんあん")
    assert (fixed.id, fixed.pos, fixed.needs_review) == (word_id, "명사, する동사, 타동사", False)
    assert word(session, "勘案", "かんなん") is None
    assert client.post(f"/api/fixes/{fix.id}/apply", json={"value": "かんあん"}).status_code == 409
    assert client.post(f"/api/fixes/{fix.id}/confirm").status_code == 409
    assert client.get("/api/fixes").json() == {"items": []}

    # 노트에 적용할 목록. 그 단어가 적힌 줄마다 승인할 때의 줄과 고친 줄이 있다.
    pending = client.get("/api/fixes/pending").json()["items"]
    assert pending == [{
        "id": fix.id, "label": "勘案 かんあん", "field": "읽기", "from": "かんなん", "to": "かんあん", "note_status": "대기",
        "lines": [
            {"file": "0001.md", "line": 4, "before": "勘案 かんなん 감안", "after": "勘案 かんあん 감안"},
            {"file": "0002.md", "line": 4, "before": "勘案 かんなん 감안, 고려", "after": "勘案 かんあん 감안, 고려"},
        ],
    }]

    # 노트를 아직 고치지 않고 다시 넣어도 옛 읽기의 단어가 새로 생기지 않는다.
    assert reimport(session) == (0, 0, 0, 0)
    assert word(session, "勘案", "かんなん") is None
    # 노트에 적용한 뒤에도 만든 수와 고친 수가 0이고 새 작업과 새 후보가 없다.
    apply_to_notes(notes, client)
    assert (notes / "0001.md").read_text(encoding="utf-8") == CARD_AN.replace("かんなん", "かんあん")
    assert client.get("/api/fixes/pending").json() == {"items": []}
    assert reimport(session) == (0, 0, 0, 0)
    session.expire_all()
    assert (fix.note_status, fix.fixed) == ("적용함", "かんあん") and fix.applied_at is not None
    assert [link.reading_type for link in session.scalars(
        select(WordKanji).where(WordKanji.word_id == word_id).order_by(WordKanji.position)
    )] == ["음독", "음독"]


def test_fix_gloss_with_my_own_value(session, notes, client):
    write(notes, "0001.md", CARD_AN)
    write(notes, "0002.md", CARD_KAN + "勘案 かんあん\n")
    run_import(session, get_settings())
    target = word(session, "提案", "ていあん")
    # 에이전트의 검사가 뜻을 의심한다.
    review.suspect(session, target, "뜻", "재안은 한국어에 없는 말이다", found_by="에이전트", suggestion="제안")
    session.commit()
    fix = review.fixes_of(session, target, only_open=True)[0]
    assert client.get(f"/api/words/{target.id}").json()["fixes"] == [{
        "id": fix.id, "kind": "word", "word": {"id": target.id, "surface": "提案", "reading": "ていあん"},
        "kanji": None, "grammar": None, "grammar_note": None, "field": "뜻", "current": "재안", "suggestion": "제안",
        "reason": "재안은 한국어에 없는 말이다", "found_by": "에이전트", "status": "대기", "fixable": True,
    }]
    # 제안을 고쳐 쓴 값으로 고친다.
    result = client.post(f"/api/fixes/{fix.id}/apply", json={"value": "제안,  안을 냄"}).json()
    assert (result["status"], result["note_status"]) == ("고침", "대기")
    assert glosses(session, word(session, "提案", "ていあん")) == ["제안", "안을 냄"]
    line, = client.get("/api/fixes/pending").json()["items"][0]["lines"]
    assert (line["before"], line["after"]) == ("提案 ていあん 재안", "提案 ていあん 제안, 안을 냄")
    assert reimport(session) == (0, 0, 0, 0)
    apply_to_notes(notes, client)
    assert reimport(session) == (0, 0, 0, 0)
    # 고친 값을 에이전트가 다시 의심해도 올라가지 않는다.
    target = word(session, "提案", "ていあん")
    assert review.suspect(session, target, "뜻", "다시 의심한다", found_by="에이전트") is None
    assert not target.needs_review


def test_gloss_fix_goes_to_every_line_of_the_word(session, notes, client):
    write(notes, "0001.md", CARD_AN.replace("かんなん", "かんあん"))
    write(notes, "0002.md", CARD_KAN.replace("かんなん", "かんあん") + "### 특\n勘案 かんあん\n")
    run_import(session, get_settings())
    target = word(session, "勘案", "かんあん")
    review.suspect(session, target, "뜻", review.CONFLICT + "감안과 고려", found_by="에이전트")
    session.commit()
    # 같은 카드에 두 번 적힌 단어라는 후보가 따로 있다. 뜻을 고쳐도 그것은 남는다.
    fix, = [f for f in review.fixes_of(session, target, only_open=True) if f.field == "뜻"]
    assert session.scalar(select(func.count()).select_from(Task).where(Task.kind == "merge_glosses")) == 1
    assert client.post(f"/api/fixes/{fix.id}/apply", json={"value": "감안"}).status_code == 200
    lines = client.get("/api/fixes/pending").json()["items"][0]["lines"]
    # 이미 같은 값인 줄은 고치지 않는다. 뜻을 적지 않은 줄에는 뜻을 적어 넣는다.
    assert [(row["file"], row["before"], row["after"]) for row in lines] == [
        ("0002.md", "勘案 かんあん 감안, 고려", "勘案 かんあん 감안"),
        ("0002.md", "勘案 かんあん", "勘案 かんあん 감안"),
    ]
    fixed = word(session, "勘案", "かんあん")
    assert glosses(session, fixed) == ["감안"]
    assert (fixed.needs_review, fixed.review_note) == (True, "같은 카드(勘)에 두 번 적혀 있다")
    # 옛 뜻으로 올라 있던 뜻 맞추기는 지운다.
    assert session.scalar(select(func.count()).select_from(Task).where(Task.kind == "merge_glosses")) == 0
    assert reimport(session) == (0, 0, 0, 0)
    apply_to_notes(notes, client)
    assert reimport(session) == (0, 0, 0, 0)


def test_confirm_closes_and_the_same_value_is_not_suspected_again(session, notes, client):
    write(notes, "0001.md", CARD_AN)
    run_import(session, get_settings())
    target = word(session, "勘案", "かんなん")
    review.suspect(session, target, "읽기", "읽기가 틀려 보인다", found_by="에이전트", suggestion="かんあん")
    review.suspect(session, target, "뜻", "뜻이 틀려 보인다", found_by="에이전트", suggestion="고려")
    session.commit()
    code, agent, gloss = review.fixes_of(session, target, only_open=True)
    # 읽기를 의심한 후보는 둘이다(코드와 에이전트). 하나를 맞음으로 닫으면 같은 값을 의심한 것이 함께 닫힌다.
    assert client.post(f"/api/fixes/{agent.id}/confirm").json() == {"id": agent.id, "status": "맞음", "needs_review": True}
    session.expire_all()
    assert (code.status, agent.status, gloss.status) == ("맞음", "맞음", "대기")
    assert (target.needs_review, target.review_note) == (True, "뜻이 틀려 보인다")
    assert client.post(f"/api/fixes/{agent.id}/confirm").status_code == 200
    assert client.post(f"/api/fixes/{gloss.id}/confirm").json()["needs_review"] is False
    assert client.post("/api/fixes/999/confirm").status_code == 404
    # 값이 같으면 다시 의심하지 않는다. 코드의 검사도, 에이전트의 검사도.
    target = word(session, "勘案", "かんなん")
    assert review.suspect(session, target, "읽기", "또 틀려 보인다", found_by="에이전트") is None
    write(notes, "0001.md", CARD_AN.replace("감안", "감안, 고려"))
    assert reimport(session)[:2] == (0, 2)
    target = word(session, "勘案", "かんなん")
    assert not target.needs_review and review.fixes_of(session, target, only_open=True) == []


def test_reading_fix_merges_into_the_existing_word(session, notes, client):
    write(notes, "0001.md", CARD_AN)
    write(notes, "어휘/생각.md", "勘案 かんあん 헤아림\n")
    write(notes, "notes/생각.md", "메모\n")
    extra = Category(name="덤")
    session.add(extra)
    session.commit()
    run_import(session, get_settings())
    wrong, right = word(session, "勘案", "かんなん"), word(session, "勘案", "かんあん")
    other = word(session, "提案", "ていあん")
    wrong_id, right_id = wrong.id, right.id
    memo = session.scalar(select(Memo))
    session.add_all([
        WordRelation(word_a_id=wrong.id, word_b_id=other.id, kind="유의", note="안을 내는 쪽", created_by="에이전트"),
        WordRelation(word_a_id=wrong.id, word_b_id=right.id, kind="동의", created_by="에이전트"),
        MemoLink(memo=memo, word=wrong, linked_by="다루는 것"),
        WordCategory(word=wrong, category=extra, assigned_by="에이전트"),
    ])
    session.commit()
    fix, = review.fixes_of(session, wrong, only_open=True)
    result = client.post(f"/api/fixes/{fix.id}/apply", json={"value": "かんあん"}).json()
    assert (result["word_id"], result["merged"], result["note_status"]) == (right_id, True, "대기")

    session.expire_all()
    assert session.get(Word, wrong_id) is None
    merged = session.get(Word, right_id)
    # 잃는 것이 없다. 뜻, 한자 연결(카드의 순서), 카테고리, 관계, 메모 연결, 후보가 남은 단어로 온다.
    assert glosses(session, merged) == ["헤아림", "감안"] and merged.source == "책"
    assert [(link.kanji.char, link.reading_type, link.card_order) for link in session.scalars(
        select(WordKanji).where(WordKanji.word_id == right_id).order_by(WordKanji.position)
    )] == [("勘", "음독", None), ("案", "음독", 1)]
    assert sorted(session.scalars(
        select(Category.name).join(WordCategory).where(WordCategory.word_id == right_id)
    )) == ["덤", "생각"]
    assert [(r.word_a_id, r.word_b_id, r.kind, r.note) for r in session.scalars(select(WordRelation))] == [
        (*sorted((right_id, other.id)), "유의", "안을 내는 쪽"),
    ]
    assert session.scalars(select(MemoLink.word_id).where(MemoLink.linked_by == "다루는 것")).all() == [right_id]
    assert session.get(Fix, fix.id).word_id == right_id
    # 두 단어가 함께 들어 있던 대기 중인 묶음에는 남은 단어가 한 번만 든다.
    batch = session.scalars(select(Task).where(Task.kind == "categorize")).one()
    assert batch.target["word"].count(right_id) == 1 and wrong_id not in batch.target["word"]
    assert [row["ref"] for row in batch.input["words"]] == list(range(1, len(batch.target["word"]) + 1))
    # 뜻이 적힌 곳마다 다르므로 넣기와 같이 뜻 맞추기를 올린다.
    task = session.scalars(select(Task).where(Task.kind == "merge_glosses", Task.status == "대기")).one()
    assert task.target == {"word": [right_id]}
    assert task.input["sources"] == [
        {"card": "案", "glosses": ["감안"]}, {"card": "어휘/생각", "glosses": ["헤아림"]},
    ]
    assert reimport(session) == (0, 0, 0, 0)
    apply_to_notes(notes, client)
    assert reimport(session) == (0, 0, 0, 0)
    assert glosses(session, session.get(Word, right_id)) == ["헤아림", "감안"]


def test_surface_fix_rebuilds_kanji_links(session, notes, client):
    write(notes, "0001.md", "## 案 책상 안\n0001\n### 음독\n感案 かんあん 감안\n### 음\nあん\n")
    run_import(session, get_settings())
    target = word(session, "感案", "かんあん")
    review.suspect(session, target, "표기", "勘案을 잘못 옮긴 것으로 보인다", found_by="에이전트", suggestion="勘案")
    session.commit()
    fix, = review.fixes_of(session, target, only_open=True)
    assert client.post(f"/api/fixes/{fix.id}/apply", json={"value": "勘 案"}).status_code == 400
    result = client.post(f"/api/fixes/{fix.id}/apply", json={"value": "勘案"}).json()
    assert (result["word_id"], result["merged"]) == (target.id, False)
    fixed = word(session, "勘案", "かんあん")
    assert fixed.id == target.id and fixed.pos == "명사, する동사, 타동사"
    assert [(link.kanji.char, link.kanji.status, link.reading_type, link.card_order) for link in session.scalars(
        select(WordKanji).where(WordKanji.word_id == fixed.id).order_by(WordKanji.position)
    )] == [("勘", "임시", "음독", None), ("案", "등록", "음독", 1)]
    # 새로 생긴 임시 한자의 뜻은 에이전트의 일로 올린다.
    task = session.scalars(select(Task).where(Task.kind == "kanji_meaning", Task.status == "대기").order_by(Task.id.desc())).first()
    assert task.target == {"kanji": ["勘"]}
    line, = client.get("/api/fixes/pending").json()["items"][0]["lines"]
    assert (line["before"], line["after"]) == ("感案 かんあん 감안", "勘案 かんあん 감안")
    assert reimport(session) == (0, 0, 0, 0)
    apply_to_notes(notes, client)
    assert reimport(session) == (0, 0, 0, 0)


def test_failed_application_is_kept_and_tried_again(session, notes, client):
    write(notes, "0001.md", CARD_AN)
    run_import(session, get_settings())
    fix, = review.fixes_of(session, word(session, "勘案", "かんなん"), only_open=True)
    assert client.post(f"/api/fixes/{fix.id}/apply", json={"value": "かんあん"}).status_code == 200
    for body in ([], {"results": {}}, {"results": [{"id": "1", "applied": True}]}, {"results": [{"id": fix.id}]}):
        assert client.post("/api/fixes/applied", json=body).status_code == 400
    report = {"results": [{"id": fix.id, "applied": False, "reason": "줄이 다르다"}, {"id": 999, "applied": True}]}
    assert client.post("/api/fixes/applied", json=report).json() == {"applied": 0, "failed": 1, "skipped": 1}
    item, = client.get("/api/fixes/pending").json()["items"]
    assert item["note_status"] == "적용 못 함"
    session.expire_all()
    assert fix.note_reason == "줄이 다르다"
    apply_to_notes(notes, client)
    session.expire_all()
    assert (fix.note_status, fix.note_reason) == ("적용함", None)
    assert client.post("/api/fixes/applied", json={"results": [{"id": fix.id, "applied": False}]}).json()["skipped"] == 1


def test_fixes_that_can_no_longer_apply_are_closed_at_import(session, notes, client):
    write(notes, "0001.md", CARD_AN)
    write(notes, "0002.md", CARD_KAN)
    run_import(session, get_settings())
    target = word(session, "勘案", "かんなん")
    review.suspect(session, word(session, "提案", "ていあん"), "뜻", "오타다", found_by="에이전트", suggestion="제안")
    session.commit()
    reading, = review.fixes_of(session, target, only_open=True)
    gloss, = review.fixes_of(session, word(session, "提案", "ていあん"), only_open=True)
    assert client.post(f"/api/fixes/{reading.id}/apply", json={"value": "かんあん"}).status_code == 200
    assert client.post(f"/api/fixes/{gloss.id}/apply", json={"value": "제안"}).status_code == 200

    # 고칠 줄이 일부만 남아 있으면 그대로 기다린다. 두 파일 가운데 하나만 손으로 바꿨다.
    write(notes, "0002.md", CARD_KAN.replace("かんなん 감안, 고려", "かんなん 고려"))
    run_import(session, get_settings())
    session.expire_all()
    assert (reading.note_status, gloss.note_status) == ("대기", "대기")
    # 고친 줄이 이미 그 자리에 있으면 적용된 것이다. 명령이 고친 뒤 알리지 못했거나 내가 손으로 고쳤다.
    write(notes, "0001.md", CARD_AN.replace("ていあん 재안", "ていあん 제안"))
    run_import(session, get_settings())
    session.expire_all()
    assert (reading.note_status, gloss.note_status, gloss.note_reason) == ("대기", "적용함", "노트의 줄이 이미 고쳐져 있었다")
    # 고칠 줄이 하나도 남지 않았고 고친 줄도 없으면 내가 다르게 고친 것이다. 더 기다리지 않는다.
    write(notes, "0001.md", CARD_AN.replace("ていあん 재안", "ていあん 제안").replace("かんなん 감안", "かんあん 감안, 헤아림"))
    run_import(session, get_settings())
    session.expire_all()
    assert (reading.note_status, reading.note_reason) == ("해당 없음", "노트의 줄이 승인할 때와 달라 적용하지 않는다")
    assert client.get("/api/fixes/pending").json() == {"items": []}


def test_two_fixes_on_one_line_survive_an_import_in_between(session, notes, client):
    write(notes, "0001.md", CARD_AN)
    run_import(session, get_settings())
    target = word(session, "勘案", "かんなん")
    review.suspect(session, target, "뜻", "뜻이 틀려 보인다", found_by="에이전트", suggestion="헤아림")
    session.commit()
    reading, gloss = review.fixes_of(session, target, only_open=True)
    assert client.post(f"/api/fixes/{reading.id}/apply", json={"value": "かんあん"}).status_code == 200
    assert client.post(f"/api/fixes/{gloss.id}/apply", json={"value": "헤아림"}).status_code == 200
    first, second = client.get("/api/fixes/pending").json()["items"]
    # 뒤의 고침은 앞의 고침이 적용된 줄을 고친다.
    assert first["lines"][0]["after"] == second["lines"][0]["before"] == "勘案 かんあん 감안"
    # 노트를 고치지 않은 채 넣어도 두 고침이 모두 남고 데이터베이스가 되돌아가지 않는다.
    assert reimport(session) == (0, 0, 0, 0)
    assert reimport(session) == (0, 0, 0, 0)
    session.expire_all()
    assert (reading.note_status, gloss.note_status) == ("대기", "대기")
    assert glosses(session, word(session, "勘案", "かんあん")) == ["헤아림"]
    assert apply_to_notes(notes, client) == ["apply", "apply"]
    assert (notes / "0001.md").read_text(encoding="utf-8") == CARD_AN.replace("かんなん 감안", "かんあん 헤아림")
    assert reimport(session) == (0, 0, 0, 0)
    session.expire_all()
    assert (reading.note_status, gloss.note_status) == ("적용함", "적용함")

    # 둘 다 노트에 적용했는데 알리지 못한 채 넣으면, 넣을 때 둘 다 적용된 것으로 닫힌다.
    for fix in (reading, gloss):
        fix.note_status, fix.applied_at = "대기", None
    session.commit()
    assert reimport(session) == (0, 0, 0, 0)
    session.expire_all()
    assert (reading.note_status, gloss.note_status) == ("적용함", "적용함")


def test_a_fix_waits_while_its_file_is_missing(session, notes, client):
    write(notes, "0001.md", CARD_AN)
    write(notes, "0002.md", CARD_KAN)
    run_import(session, get_settings())
    fix, = review.fixes_of(session, word(session, "勘案", "かんなん"), only_open=True)
    assert client.post(f"/api/fixes/{fix.id}/apply", json={"value": "かんあん"}).status_code == 200
    # 파일 하나가 폴더에서 잠시 빠진 채 넣는다. 고침을 닫지 않고 기다린다.
    kept = (notes / "0002.md").read_text(encoding="utf-8")
    (notes / "0002.md").unlink()
    run_import(session, get_settings())
    session.expire_all()
    assert fix.note_status == "대기"
    # 있는 파일의 줄은 적용한 것으로 치고 읽는다. 옛 읽기의 단어가 다시 생기지 않는다.
    assert word(session, "勘案", "かんなん") is None
    write(notes, "0002.md", kept)
    run_import(session, get_settings())
    assert apply_to_notes(notes, client) == ["apply"]
    assert reimport(session) == (0, 0, 0, 0)
    assert word(session, "勘案", "かんなん") is None


def test_lines_that_inherit_a_gloss_are_not_changed_behind_my_back(session, notes, client):
    card = "## 明 밝을 명\n0003\n### 특\n明日 あした 내일\n明日 あす\n明日 みょうにち\n### 음\nめい\n"
    write(notes, "0003.md", card)
    run_import(session, get_settings())
    tomorrow, other = word(session, "明日", "あした"), word(session, "明日", "みょうにち")
    review.suspect(session, tomorrow, "뜻", "뜻이 틀려 보인다", found_by="에이전트", suggestion="다음 날")
    review.suspect(session, tomorrow, "표기", "표기가 틀려 보인다", found_by="에이전트", suggestion="明目")
    review.suspect(session, other, "뜻", "뜻이 틀려 보인다", found_by="에이전트", suggestion="명일")
    session.commit()
    gloss, surface = review.fixes_of(session, tomorrow, only_open=True)
    # 윗줄의 뜻을 고치면 물려받는 아랫줄의 단어도 뜻이 바뀌고, 표기를 고치면 아랫줄이 뜻을 잃는다. 물린다.
    for fix, value in ((gloss, "다음 날"), (surface, "明目")):
        response = client.post(f"/api/fixes/{fix.id}/apply", json={"value": value})
        assert response.status_code == 409 and "물려받는 줄이 있어(明日 あす)" in response.json()["message"]
    session.expire_all()
    assert (gloss.status, surface.status, glosses(session, tomorrow)) == ("대기", "대기", ["내일"])
    # 맨 아랫줄에는 물려받는 줄이 없다. 그 줄에 뜻을 적어 넣는다.
    last, = review.fixes_of(session, other, only_open=True)
    assert client.post(f"/api/fixes/{last.id}/apply", json={"value": "명일"}).status_code == 200
    line, = client.get("/api/fixes/pending").json()["items"][0]["lines"]
    assert (line["before"], line["after"]) == ("明日 みょうにち", "明日 みょうにち 명일")
    assert reimport(session) == (0, 0, 0, 0)
    assert apply_to_notes(notes, client) == ["apply"]
    assert reimport(session) == (0, 0, 0, 0)
    assert glosses(session, word(session, "明日", "あす")) == ["내일"]


def test_kana_word_surface_is_also_its_reading(session, notes, client):
    write(notes, "어휘/시간.md", "とっくり 벌써\n")
    run_import(session, get_settings())
    target = word(session, "とっくり", "とっくり")
    review.suspect(session, target, "표기", "とっくに를 잘못 옮긴 것으로 보인다", found_by="에이전트", suggestion="とっくに")
    review.suspect(session, target, "읽기", "읽기가 틀려 보인다", found_by="에이전트", suggestion="とっくに")
    session.commit()
    surface, reading = review.fixes_of(session, target, only_open=True)
    # 읽기 칸이 없는 줄이다. 읽기만은 고칠 수 없다.
    assert client.post(f"/api/fixes/{reading.id}/apply", json={"value": "とっくに"}).status_code == 409
    result = client.post(f"/api/fixes/{surface.id}/apply", json={"value": "とっくに"}).json()
    assert result["note_status"] == "대기"
    fixed = word(session, "とっくに", "とっくに")
    assert fixed.id == target.id and fixed.pos == "부사"
    line, = client.get("/api/fixes/pending").json()["items"][0]["lines"]
    assert (line["before"], line["after"]) == ("とっくり 벌써", "とっくに 벌써")
    assert reimport(session) == (0, 0, 0, 0)
    assert apply_to_notes(notes, client) == ["apply"]
    assert reimport(session) == (0, 0, 0, 0)


def test_my_fix_and_my_confirmation_are_remembered_by_value(session, notes, client):
    write(notes, "0001.md", CARD_AN)
    run_import(session, get_settings())
    target = word(session, "提案", "ていあん")
    review.suspect(session, target, "뜻", "오타다", found_by="에이전트", suggestion="제안")
    session.commit()
    fix, = review.fixes_of(session, target, only_open=True)
    # 쉼표를 어떻게 적든 나눈 뒤 다시 이은 꼴로 적어 둔다. 그래야 같은 값을 다시 의심하지 않는다.
    assert client.post(f"/api/fixes/{fix.id}/apply", json={"value": "제안,안을 냄、  제안"}).status_code == 200
    session.expire_all()
    assert fix.fixed == "제안, 안을 냄"
    assert client.get("/api/fixes/pending").json()["items"][0]["lines"][0]["after"] == "提案 ていあん 제안, 안을 냄"
    assert review.suspect(session, target, "뜻", "또 의심한다", found_by="에이전트") is None

    # 맞다고 한 것은 후보를 올릴 때의 값이 아니라 화면에 보인 지금 값이다.
    other = word(session, "勘案", "かんなん")
    review.suspect(session, other, "뜻", "뜻이 많다", found_by="에이전트", current="감안, 고려")
    session.commit()
    kept = [f for f in review.fixes_of(session, other, only_open=True) if f.field == "뜻"][0]
    assert client.post(f"/api/fixes/{kept.id}/confirm").status_code == 200
    session.expire_all()
    assert kept.current == "감안"
    assert review.suspect(session, other, "뜻", "또 의심한다", found_by="에이전트") is None


def test_surface_fix_rechecks_with_the_new_value(session, notes, client):
    write(notes, "0001.md", "## 案 책상 안\n0001\n### 음독\n勘按 かんなん 감안\n提案 ていあん 제안\n### 음\nあん\n")
    run_import(session, get_settings())
    target = word(session, "勘按", "かんなん")
    assert target.review_note == "카드의 한자(案)가 표기에 없다"
    review.suspect(session, target, "표기", "勘案을 잘못 옮긴 것으로 보인다", found_by="에이전트", suggestion="勘案")
    session.commit()
    check = session.scalars(select(Task).where(Task.kind == "check_words")).one()
    assert [row["surface"] for row in check.input["words"]] == ["勘按", "提案"]
    fix = [f for f in review.fixes_of(session, target, only_open=True) if f.field == "표기"][0]
    assert client.post(f"/api/fixes/{fix.id}/apply", json={"value": "勘案"}).status_code == 200
    fixed = word(session, "勘案", "かんなん")
    # 옛 표기에 붙어 있던 코드의 후보는 사라지고, 새 표기로 다시 검사해 읽기가 사전과 다르다고 올린다.
    assert [(f.field, f.reason, f.suggestion) for f in review.fixes_of(session, fixed, only_open=True)] == [
        ("읽기", "사전의 읽기: かんあん", "かんあん"),
    ]
    assert fixed.review_note == "사전의 읽기: かんあん"
    # 대기 중인 에이전트의 검사는 빼지 않고 지금 값으로 묻게 한다.
    session.expire_all()
    assert check.status == "대기" and check.target["word"][0] == fixed.id
    assert [(row["ref"], row["surface"], row["reading"], row["in_dict"]) for row in check.input["words"]] == [
        (1, "勘案", "かんなん", True), (2, "提案", "ていあん", False),
    ]
    assert not fixed.agent_done
    assert reimport(session) == (0, 0, 0, 0)


def test_tasks_of_a_word_being_added_on_screen_are_left_alone(session, notes, client):
    from yomori.models import Intake

    write(notes, "0001.md", CARD_AN)
    run_import(session, get_settings())
    wrong = word(session, "勘案", "かんなん")
    typed = Word(surface="勘案", reading="かんあん", source="화면 입력", agent_done=False)
    intake = Intake(word=typed, surface="勘案", reading="かんあん", step="한자 연결", status="진행 중", in_dict=True)
    session.add_all([typed, intake])
    session.flush()
    asking = Task(kind="reading_type", input={"words": [{"ref": 1, "surface": "勘案", "reading": "かんあん", "kanji": []}]},
                  target={"word": [typed.id]}, status="대기", origin="화면 입력", intake=intake)
    late = Task(kind="merge_glosses", input={"word": {}, "sources": [{"card": "案", "glosses": ["감안"]}]},
                target={"word": [wrong.id]}, status="진행 중", origin="넣기")
    session.add_all([asking, late])
    session.commit()
    fix, = review.fixes_of(session, wrong, only_open=True)
    result = client.post(f"/api/fixes/{fix.id}/apply", json={"value": "かんあん"}).json()
    assert (result["word_id"], result["merged"]) == (typed.id, True)
    session.expire_all()
    # 화면 입력이 올린 작업은 지우지 않는다. 지우면 그 단어의 단계가 넘어가지 못한다. 같은 것을 또 묻지도 않는다.
    assert asking.status == "대기" and asking.target == {"word": [typed.id]}
    assert [task.id for task in session.scalars(select(Task).where(Task.kind == "reading_type"))
            if typed.id in task.target["word"]] == [asking.id]
    assert (intake.word_id, intake.status, typed.agent_done) == (typed.id, "진행 중", False)
    assert late.target == {"word": [typed.id]}


def test_late_answers_do_not_undo_my_fix(session, notes, client):
    write(notes, "0001.md", CARD_AN.replace("かんなん 감안", "かんなん 감안, 고려"))
    run_import(session, get_settings())
    target = word(session, "勘案", "かんなん")
    review.suspect(session, target, "뜻", "뜻이 많다", found_by="에이전트", suggestion="고려")
    late = Task(kind="merge_glosses", input={"word": {}, "sources": [{"card": "案", "glosses": ["감안", "고려"]}]},
                target={"word": [target.id]}, status="진행 중", origin="넣기")
    session.add(late)
    session.commit()
    fix = [f for f in review.fixes_of(session, target, only_open=True) if f.field == "뜻"][0]
    assert client.post(f"/api/fixes/{fix.id}/apply", json={"value": "고려, 감안"}).status_code == 200
    # 받아 간 사이에 내가 뜻을 고쳤다. 옛 뜻으로 맞춘 답은 넣지 않는다.
    response = client.post(f"/api/agent/tasks/{late.id}/result", json={
        "output": {"result": "merged", "glosses": ["감안"], "note": ""}, "tokens": 1,
    })
    assert response.status_code == 200
    assert glosses(session, word(session, "勘案", "かんなん")) == ["고려", "감안"]


def test_words_outside_the_notes_and_kanji_are_fixed_in_the_database_only(session, notes, client):
    write(notes, "0001.md", CARD_AN)
    run_import(session, get_settings())
    typed = Word(surface="半月", reading="はんげつ", source="화면 입력", agent_done=True)
    session.add_all([typed, WordGloss(word=typed, position=1, gloss="반월", written_by="에이전트")])
    kanji = session.scalar(select(Kanji).where(Kanji.char == "勘"))
    kanji.meaning = "헤아릴 간"
    session.flush()
    review.suspect(session, typed, "뜻", "뜻을 에이전트가 확신하지 못했다", found_by="에이전트")
    review.suspect(session, kanji, "뜻", review.MEANING_UNSURE, found_by="에이전트")
    session.commit()
    word_fix, = review.fixes_of(session, typed, only_open=True)
    kanji_fix, = review.fixes_of(session, kanji, only_open=True)

    result = client.post(f"/api/fixes/{word_fix.id}/apply", json={"value": "반달"}).json()
    assert (result["note_status"], result["note_reason"]) == ("해당 없음", "노트에 없는 단어다")
    session.expire_all()
    line, = session.scalars(select(WordGloss).where(WordGloss.word_id == typed.id))
    assert (line.gloss, line.written_by, line.edited) == ("반달", "옮겨 적음", True)

    shown = client.get("/api/kanji/勘").json()["fixes"]
    assert [(item["kind"], item["kanji"], item["current"]) for item in shown] == [("kanji", {"char": "勘"}, "헤아릴 간")]
    result = client.post(f"/api/fixes/{kanji_fix.id}/apply", json={"value": "헤아릴 감"}).json()
    assert result == {
        "id": kanji_fix.id, "status": "고침", "kind": "kanji", "char": "勘", "merged": False,
        "note_status": "해당 없음", "note_reason": "한자의 뜻은 노트에 적용하지 않는다", "needs_review": False,
    }
    session.expire_all()
    assert (kanji.meaning, kanji.edited, kanji.needs_review) == ("헤아릴 감", True, False)
    assert client.get("/api/fixes/pending").json() == {"items": []}


def test_lines_that_cannot_be_told_apart_or_found(session, notes, client, monkeypatch, tmp_path):
    # 같은 글의 줄이 단어 줄이 아닌 곳(훈 줄)에도 있으면 가릴 수 없어 물린다. 데이터베이스도 고치지 않는다.
    write(notes, "0001.md", "## 案 책상 안\n0001\n### 음독\n勘案 かんなん 감안\n勘案 かんあん\n### 훈\n勘案 かんあん\n### 음\nあん\n")
    run_import(session, get_settings())
    target = word(session, "勘案", "かんあん")
    review.suspect(session, target, "읽기", "틀려 보인다", found_by="에이전트", suggestion="かんがん")
    session.commit()
    fix, = review.fixes_of(session, target, only_open=True)
    response = client.post(f"/api/fixes/{fix.id}/apply", json={"value": "かんがん"})
    assert response.status_code == 409 and "가릴 수 없다" in response.json()["message"]
    session.expire_all()
    assert (fix.status, target.reading, target.needs_review) == ("대기", "かんあん", True)

    # 서버에 노트 폴더가 없으면 고칠 줄을 찾을 수 없다. 노트에서 온 단어는 데이터베이스만 고치지 않는다.
    wrong = word(session, "勘案", "かんなん")
    fix, = review.fixes_of(session, wrong, only_open=True)
    monkeypatch.setenv("YOMORI_NOTES_DIR", str(tmp_path / "없는 폴더"))
    response = client.post(f"/api/fixes/{fix.id}/apply", json={"value": "かんあん"})
    assert response.status_code == 409 and "노트 폴더가 없어" in response.json()["message"]
    session.expire_all()
    assert (fix.status, wrong.reading) == ("대기", "かんなん")


def test_a_word_gone_from_the_notes_is_fixed_in_the_database(session, notes, client):
    write(notes, "0001.md", CARD_AN)
    run_import(session, get_settings())
    # 옵시디언에서 그 줄을 손으로 고쳐 다시 넣었다. 옛 읽기의 단어가 후보와 함께 남는다.
    write(notes, "0001.md", CARD_AN.replace("かんなん", "かんあん"))
    run_import(session, get_settings())
    old, new = word(session, "勘案", "かんなん"), word(session, "勘案", "かんあん")
    assert old.needs_review and not new.needs_review
    fix, = review.fixes_of(session, old, only_open=True)
    # 남은 후보를 고치면 노트에 적용할 것 없이 새 단어로 합쳐진다.
    result = client.post(f"/api/fixes/{fix.id}/apply", json={"value": "かんあん"}).json()
    assert (result["word_id"], result["merged"], result["note_status"], result["note_reason"]) == (
        new.id, True, "해당 없음", "노트에 없는 단어다")
    assert word(session, "勘案", "かんなん") is None
    assert client.get("/api/fixes/pending").json() == {"items": []}
    assert reimport(session) == (0, 0, 0, 0)


def test_old_confirm_closes_every_candidate(session, notes, client):
    write(notes, "0001.md", CARD_AN_MORE)
    run_import(session, get_settings())
    target = word(session, "明日", "めいにち")
    assert len(review.fixes_of(session, target, only_open=True)) == 3
    assert client.post(f"/api/words/{target.id}/confirm").status_code == 204
    session.expire_all()
    assert not target.needs_review and {f.status for f in review.fixes_of(session, target)} == {"맞음"}


@pytest.mark.parametrize("raw, field, value, vocabulary, after", [
    ("工面 くめん 공면", "뜻", "융통, 변통", False, "工面 くめん 융통, 변통"),
    ("  工面\tくめん　공면,  공명  ", "뜻", "융통", False, "  工面\tくめん　융통  "),
    ("  工面\tくめん　공면  ", "읽기", "くめえん", False, "  工面\tくめえん　공면  "),
    ("  工面\tくめん　공면  ", "표기", "工麺", False, "  工麺\tくめん　공면  "),
    ("明日 あす", "뜻", "내일", False, "明日 あす 내일"),
    ("明日 あす  ", "뜻", "내일", False, "明日 あす 내일  "),
    ("とっくに 벌써", "뜻", "진작에", True, "とっくに 진작에"),
    ("とっくに 벌써", "읽기", "とくに", True, None),
    ("急きょ きゅうきょ 급히", "읽기", "きゅうきよ", True, "急きょ きゅうきよ 급히"),
    ("- 工面 くめん", "뜻", "융통", False, None),
    ("工面 くめん 공면", "줄", "훈독", False, None),
    ("工面 くめん 공면", "읽기", "くめん 공", False, None),
])
def test_edit_line_changes_one_field_and_nothing_else(raw, field, value, vocabulary, after):
    assert notefix.edit_line(raw, field, value, vocabulary=vocabulary) == after


def test_virtual_texts_apply_a_fix_only_when_every_line_matches(tmp_path):
    write(tmp_path, "0001.md", "## 案 책상 안\r\n0001\r\n### 음독\r\n勘案 かんなん 감안\r\n勘案 かんなん 감안\r\n")
    write(tmp_path, "어휘/생각.md", "勘案 かんなん 헤아림\n")
    one = {"file": "0001.md", "line": 4, "before": "勘案 かんなん 감안", "after": "勘案 かんあん 감안"}
    two = {"file": "어휘/생각.md", "line": 1, "before": "勘案 かんなん 헤아림", "after": "勘案 かんあん 헤아림"}
    # 같은 글의 줄이 둘인데 하나만 승인했으면 건너뛴다.
    assert notefix.virtual_texts(tmp_path, [[one, two]]) == {}
    texts = notefix.virtual_texts(tmp_path, [[one, {**one, "line": 5}, two]])
    assert texts["0001.md"].split("\n")[3:5] == ["勘案 かんあん 감안", "勘案 かんあん 감안"]
    assert texts["어휘/생각.md"] == "勘案 かんあん 헤아림\n"
    # 한 파일의 줄이 다르면 그 고침은 다른 파일에도 적용하지 않는다.
    assert notefix.virtual_texts(tmp_path, [[{**one, "before": "勘案 かんなん 감"}, two]]) == {}
    # 승인한 순서대로 적용한다. 뒤의 고침은 앞의 고침이 적용된 줄을 본다.
    later = {"file": "어휘/생각.md", "line": 1, "before": "勘案 かんあん 헤아림", "after": "勘案 かんあん 고려"}
    assert notefix.virtual_texts(tmp_path, [[two], [later]]) == {"어휘/생각.md": "勘案 かんあん 고려\n"}
    assert notefix.virtual_texts(tmp_path, [[later], [two]]) == {"어휘/생각.md": "勘案 かんあん 헤아림\n"}


def test_migration_moves_written_reasons_into_candidates(database):
    from alembic import command
    from sqlalchemy.orm import Session

    config, engine = database
    command.downgrade(config, "0003")
    agent = "뜻: 한국어에서 쓰지 않는 말이다 / 다른 말이다 (제안: 융통, (돈을) 변통)"
    with Session(engine) as session:
        session.execute(Word.__table__.insert(), [
            {"surface": "工面", "reading": "くめい", "source": "책", "needs_review": True, "edited": False, "agent_done": True,
             "review_note": f"사전의 읽기: くめん / {agent} / 읽기 종류를 에이전트가 확신하지 못했다"},
            {"surface": "明日", "reading": "あす", "source": "책", "needs_review": False, "edited": False, "agent_done": True,
             "review_note": "사전의 읽기: あした, あす"},
            {"surface": "工場", "reading": "こうじょう", "source": "책", "needs_review": True, "edited": False, "agent_done": True,
             "review_note": "손으로 적은 이유"},
        ])
        session.execute(Kanji.__table__.insert(), [
            {"char": "峠", "status": "임시", "meaning": "고개", "needs_review": True, "edited": False,
             "review_note": "뜻을 에이전트가 확신하지 못했다"},
        ])
        session.execute(WordGloss.__table__.insert(), [
            {"word_id": 1, "position": 1, "gloss": "공면", "gloss_key": "공면", "written_by": "옮겨 적음", "edited": False},
        ])
        session.commit()
    command.upgrade(config, "head")
    with Session(engine) as session:
        rows = [(f.word_id, f.kanji_id, f.field, f.current, f.suggestion, f.reason, f.found_by, f.status)
                for f in session.scalars(select(Fix).order_by(Fix.id))]
        assert rows == [
            (1, None, "읽기", "くめい", "くめん", "사전의 읽기: くめん", "코드", "대기"),
            (1, None, "뜻", "공면", "융통, (돈을) 변통", "한국어에서 쓰지 않는 말이다 / 다른 말이다", "에이전트", "대기"),
            (1, None, "그 밖", None, None, "읽기 종류를 에이전트가 확신하지 못했다", "에이전트", "대기"),
            # 이미 맞다고 한 것은 "맞음"으로 옮긴다. 읽기가 여럿이면 제안을 적지 않는다.
            (2, None, "읽기", "あす", None, "사전의 읽기: あした, あす", "코드", "맞음"),
            # 꼴을 알아보지 못한 글은 잃지 않고 "그 밖"으로 둔다.
            (3, None, "그 밖", None, None, "손으로 적은 이유", "에이전트", "대기"),
            (None, 1, "뜻", "고개", None, "뜻을 에이전트가 확신하지 못했다", "에이전트", "대기"),
        ]
        # 적혀 있던 글은 그대로 남고, 후보의 글을 이으면 그 글이 된다.
        word = session.get(Word, 1)
        assert " / ".join(f.note for f in review.fixes_of(session, word)) == word.review_note
        assert word.needs_review and not session.get(Word, 2).needs_review

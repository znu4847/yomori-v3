from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event

from test_admin import BACKEND_OPTIONS
from yomori.main import create_app
from yomori.models import (
    Category, Intake, Kanji, KanjiReading, Memo, MemoLink, Word, WordCategory,
    WordGloss, WordKanji, WordRelation,
)


@pytest.fixture
def client(database):
    with TestClient(create_app(), backend_options=BACKEND_OPTIONS) as client:
        yield client


def test_kanji_list_order_and_review(session, client):
    temporary = Kanji(char="袋", status="임시", book_id="1")
    later = Kanji(char="日", status="등록", book_id="10")
    first = Kanji(char="明", status="등록", book_id="2", needs_review=True)
    tied = Kanji(char="名", status="등록", book_id="02")
    no_number = Kanji(char="工", status="등록")
    empty_number = Kanji(char="命", status="등록", book_id="")
    last = Kanji(char="勘", status="임시")
    word = Word(surface="名前", reading="なまえ", source="책", needs_review=True)
    session.add_all([temporary, later, first, tied, no_number, empty_number, last, word])
    session.flush()
    session.add(WordKanji(word=word, kanji=tied, position=1))
    session.commit()

    statements = []
    with client.app.state.sessions() as app_session:
        engine = app_session.get_bind()

    def record(_conn, _cursor, statement, _parameters, _context, _executemany):
        statements.append(statement)

    event.listen(engine, "before_cursor_execute", record)
    try:
        response = client.get("/api/kanji")
    finally:
        event.remove(engine, "before_cursor_execute", record)

    assert response.status_code == 200
    assert response.json() == {"items": [
        {"char": "明", "status": "등록", "has_review": True},
        {"char": "名", "status": "등록", "has_review": True},
        {"char": "日", "status": "등록", "has_review": False},
        {"char": "工", "status": "등록", "has_review": False},
        {"char": "命", "status": "등록", "has_review": False},
        {"char": "袋", "status": "임시", "has_review": False},
        {"char": "勘", "status": "임시", "has_review": False},
    ]}
    assert len(statements) <= 3


def test_kanji_detail(session, client):
    main = Kanji(char="明", status="등록", book_id="0001", meaning="밝을 명", review_note="이전 이유")
    same_later = Kanji(char="命", status="등록", book_id="10")
    same_first = Kanji(char="名", status="등록", book_id="2", needs_review=True)
    day = Kanji(char="日", status="등록")
    session.add_all([main, same_later, same_first, day])
    session.flush()
    session.add_all([
        KanjiReading(kanji=main, kind="음", reading="みょう"),
        KanjiReading(kanji=main, kind="훈", surface="明るい", reading="あかるい"),
        KanjiReading(kanji=main, kind="음", reading="めい"),
        KanjiReading(kanji=main, kind="음", reading="みん"),
        KanjiReading(kanji=main, kind="훈", surface="明かり", reading="あかり"),
        KanjiReading(kanji=same_later, kind="음", reading="めい"),
        KanjiReading(kanji=same_first, kind="음", reading="めい"),
        KanjiReading(kanji=same_first, kind="음", reading="みょう"),
        KanjiReading(kanji=day, kind="훈", surface="日", reading="めい"),
    ])
    repeated = Word(surface="明明明", reading="めいめいめい", source="책", agent_done=True)
    first_reading = Word(surface="明日", reading="あした", source="책", agent_done=True)
    second_reading = Word(surface="明日", reading="あす", source="책", needs_review=True)
    linked_later = Word(surface="明暗", reading="めいあん", source="책", agent_done=True)
    linked_earlier = Word(surface="明朝", reading="ミョウチョウ", source="책", agent_done=True)
    kun = Word(surface="明かり", reading="あかり", source="책", agent_done=True)
    session.add_all([linked_later, linked_earlier, repeated, first_reading, second_reading, kun])
    session.flush()
    session.add_all([
        WordKanji(word=repeated, kanji=main, position=1, reading_type="음독", card_order=7),
        WordKanji(word=repeated, kanji=main, position=2, reading_type="음독", card_order=1),
        WordKanji(word=repeated, kanji=main, position=3, reading_type="모름"),
        WordKanji(word=first_reading, kanji=main, position=1, reading_type="음독", card_order=2),
        WordKanji(word=first_reading, kanji=day, position=2, reading_type="음독"),
        WordKanji(word=second_reading, kanji=main, position=1, reading_type="음독"),
        WordKanji(word=linked_later, kanji=main, position=1, reading_type="음독"),
        WordKanji(word=linked_earlier, kanji=main, position=1, reading_type="음독"),
        WordKanji(word=kun, kanji=main, position=1, reading_type="훈독"),
        WordGloss(word=first_reading, position=2, gloss="이튿날", written_by="옮겨 적음"),
        WordGloss(word=first_reading, position=1, gloss="내일", written_by="옮겨 적음"),
        WordGloss(word=second_reading, position=1, gloss="다음 날", written_by="에이전트"),
    ])
    source = Memo(slug="明日", kind="단어 자료", original="읽기")
    pending = Memo(slug="あく", original="원본")
    ready = Memo(slug="あかり", kind="설명", original="원본")
    session.add_all([
        MemoLink(memo=source, kanji=main, linked_by="카드 링크"),
        MemoLink(memo=pending, kanji=main, linked_by="카드 링크"),
        MemoLink(memo=pending, kanji=main, linked_by="다루는 것"),
        MemoLink(memo=ready, kanji=main, linked_by="다루는 것"),
    ])
    first_id, second_id = first_reading.id, second_reading.id
    session.commit()

    response = client.get("/api/kanji/明")
    assert response.status_code == 200
    detail = response.json()
    assert detail["on"] == ["みょう", "めい", "みん"]
    assert detail["kun"] == [
        {"surface": "明るい", "reading": "あかるい"},
        {"surface": "明かり", "reading": "あかり"},
    ]
    assert detail["word_count"] == 6
    assert detail["review_note"] == "이전 이유"
    assert [group["reading_type"] for group in detail["groups"]] == ["음독", "훈독", "모름"]
    on, kun_group, unknown = [group["words"] for group in detail["groups"]]
    assert [card["surface"] for card in on] == ["明明明", "明日", "明朝", "明暗"]
    assert [card["surface"] for card in kun_group] == ["明かり"]
    assert [card["surface"] for card in unknown] == ["明明明"]
    assert len(on[0]["readings"]) == 1
    assert on[1] == {
        "surface": "明日",
        "readings": [{"id": first_id, "reading": "あした"}, {"id": second_id, "reading": "あす"}],
        "glosses": ["내일", "이튿날"],
        "kanji": [{"char": "明", "status": "등록"}, {"char": "日", "status": "등록"}],
        "needs_review": True,
        "processing": True,
    }

    name = {"char": "名", "status": "등록", "has_review": True}
    life = {"char": "命", "status": "등록", "has_review": False}
    assert detail["same_on"] == [
        {"reading": "みょう", "kanji": [name]},
        {"reading": "めい", "kanji": [name, life]},
    ]
    assert detail["memos"] == [{"slug": "あかり"}, {"slug": "あく"}]


def test_temporary_kanji_detail(session, client):
    kanji = Kanji(char="袋", status="임시", book_id="0001", meaning="")
    session.add(KanjiReading(kanji=kanji, kind="음", reading="たい", written_by="에이전트"))
    session.commit()

    response = client.get("/api/kanji/袋")
    assert response.status_code == 200
    # 임시 한자에도 에이전트가 채운 음훈이 보인다(35).
    assert response.json() == {
        "char": "袋", "book_id": None, "meaning": None, "status": "임시",
        "needs_review": False, "review_note": None, "fixes": [], "on": ["たい"], "kun": [], "readings_filled_by": "에이전트",
        "word_count": 0, "groups": [], "same_on": [], "radical": None, "similar": [], "same_part": [], "same_sound": [], "memos": [],
    }


def test_word_detail(session, client):
    source = Memo(slug="明日", kind="단어 자료", original="읽기")
    pending = Memo(slug="あく", original="원본")
    other_first = Word(surface="明日", reading="あす", source="책", agent_done=True)
    word = Word(
        surface="明日", reading="あした", source="메모", source_memo=source, pos="명사",
        needs_review=True, review_note="읽기 확인", agent_done=True,
    )
    other_last = Word(surface="明日", reading="みょうにち", source="책", agent_done=True)
    same_last = Word(surface="朝", reading="あした", source="책", agent_done=True)
    same_first = Word(surface="あした", reading="あした", source="어휘 노트", agent_done=True)
    session.add_all([source, pending, other_first, word, other_last, same_last, same_first])
    session.flush()
    bright = Kanji(char="明", status="등록", meaning="밝을 명")
    day = Kanji(char="日", status="임시")
    categories = [Category(name=name) for name in ("시간", "강조", "학교", "가나")]
    session.add_all(categories)
    session.flush()
    session.add_all([
        WordGloss(word=word, position=2, gloss="다음 날", written_by="에이전트"),
        WordGloss(word=word, position=1, gloss="내일", written_by="옮겨 적음"),
        WordGloss(word=other_first, position=2, gloss="이튿날", written_by="옮겨 적음"),
        WordGloss(word=other_first, position=1, gloss="내일", written_by="옮겨 적음"),
        WordKanji(word=word, kanji=day, position=2, reading_type="특"),
        WordKanji(word=word, kanji=bright, position=1, reading_type="특"),
        WordCategory(word=word, category=categories[0], assigned_by="나"),
        WordCategory(word=word, category=categories[1], assigned_by="에이전트"),
        WordCategory(word=word, category=categories[2], assigned_by="나"),
        WordCategory(word=word, category=categories[3], assigned_by="에이전트"),
        WordRelation(word_a=other_first, word_b=word, kind="유의", created_by="나", note="먼저 온 관계"),
        WordRelation(word_a=word, word_b=other_last, kind="유의", created_by="나", note="나중 관계"),
        MemoLink(memo=source, word=word, linked_by="카드 링크"),
        MemoLink(memo=pending, word=word, linked_by="카드 링크"),
        MemoLink(memo=pending, word=word, linked_by="다루는 것"),
    ])
    word_id, other_first_id, other_last_id = word.id, other_first.id, other_last.id
    category_ids = [category.id for category in categories]
    session.commit()

    response = client.get(f"/api/words/{word_id}")
    assert response.status_code == 200
    detail = response.json()
    assert detail["source"] == "메모" and detail["source_memo"] == "明日"
    assert detail["pos"] == "명사"
    assert detail["glosses"] == [
        {"gloss": "내일", "written_by": "옮겨 적음"}, {"gloss": "다음 날", "written_by": "에이전트"},
    ]
    assert detail["kanji"] == [
        {"char": "明", "meaning": "밝을 명", "status": "등록", "reading_type": "특"},
        {"char": "日", "meaning": None, "status": "임시", "reading_type": "특"},
    ]
    assert detail["categories"] == [
        {"id": category_ids[0], "name": "시간", "assigned_by": "나"},
        {"id": category_ids[2], "name": "학교", "assigned_by": "나"},
        {"id": category_ids[3], "name": "가나", "assigned_by": "에이전트"},
        {"id": category_ids[1], "name": "강조", "assigned_by": "에이전트"},
    ]
    assert detail["other_readings"] == [
        {"id": other_first_id, "reading": "あす", "glosses": ["내일", "이튿날"]},
        {"id": other_last_id, "reading": "みょうにち", "glosses": []},
    ]
    assert [card["surface"] for card in detail["same_reading"]] == ["あした", "朝"]
    assert detail["same_reading"][0]["kanji"] == []
    assert detail["relations"]["동의"] == detail["relations"]["반의"] == []
    assert [(item["word"]["readings"], item["note"]) for item in detail["relations"]["유의"]] == [
        ([{"id": other_first_id, "reading": "あす"}], "먼저 온 관계"),
        ([{"id": other_last_id, "reading": "みょうにち"}], "나중 관계"),
    ]
    assert detail["memos"] == [{"slug": "あく"}]
    assert detail["processing"] is None


def test_processing_uses_latest_intake_and_handles_missing_steps(session, client):
    registered = Word(surface="勘案", reading="かんあん", source="화면 입력")
    null_step = Word(surface="確認", reading="かくにん", source="화면 입력")
    imported = Word(surface="もう", reading="もう", source="어휘 노트")
    session.add_all([registered, null_step, imported])
    session.flush()
    newest = datetime(2026, 11, 29, tzinfo=timezone.utc)
    older = datetime(2026, 11, 28, tzinfo=timezone.utc)
    session.add_all([
        Intake(word=registered, surface="勘案", step="메모", status="대기", created_at=newest),
        Intake(word=registered, surface="勘案", step="카테고리", status="불가", created_at=newest),
        Intake(word=registered, surface="勘案", step="뜻 쓰기", status="진행 중", created_at=older),
        Intake(word=null_step, surface="確認", status="대기"),
    ])
    registered_id, null_step_id, imported_id = registered.id, null_step.id, imported.id
    session.commit()

    assert client.get(f"/api/words/{registered_id}").json()["processing"] == {
        "step": "카테고리", "step_index": 4, "status": "불가",
    }
    assert client.get(f"/api/words/{null_step_id}").json()["processing"] == {
        "step": None, "step_index": 0, "status": "대기",
    }
    kana = client.get(f"/api/words/{imported_id}").json()
    assert kana["processing"] == {"step": None, "step_index": 0, "status": "진행 중"}
    assert kana["kanji"] == [] and kana["source_memo"] is None


def test_confirm_clears_only_review_flag(session, client):
    kanji = Kanji(char="工", status="등록", needs_review=True, edited=True, review_note="한자 이유")
    word = Word(surface="工事", reading="こうじ", source="책", needs_review=True, review_note="단어 이유")
    session.add(WordKanji(word=word, kanji=kanji, position=1))
    session.commit()
    word_url = f"/api/words/{word.id}"

    for path in ("/api/kanji/工", word_url):
        for _ in range(2):
            response = client.post(f"{path}/confirm")
            assert response.status_code == 204 and response.content == b""
        assert client.get(path).json()["needs_review"] is False
        assert client.get("/api/kanji").json()["items"][0]["has_review"] == (path != word_url)

    session.refresh(kanji)
    session.refresh(word)
    assert kanji.edited and not word.edited
    assert (kanji.review_note, word.review_note) == ("한자 이유", "단어 이유")


@pytest.mark.parametrize("method,suffix", [("GET", ""), ("POST", "/confirm")])
def test_errors_have_api_shape(client, method, suffix):
    for path, message in (("/api/kanji/明", "그런 한자가 없다"), ("/api/words/1", "그런 단어가 없다")):
        response = client.request(method, path + suffix)
        assert response.status_code == 404
        assert response.json() == {"code": "not_found", "message": message}

    for path in ("/api/kanji/明日", "/api/words/x", "/api/words/1.5", "/api/words/1_0"):
        response = client.request(method, path + suffix)
        assert response.status_code == 400
        assert set(response.json()) == {"code", "message"}
        assert response.json()["code"] == "invalid" and response.json()["message"]

from sqlalchemy import select

from test_api_browse import client  # noqa: F401
from yomori.models import Category, Kanji, SuggestedCategory, Word, WordCategory, WordGloss, WordKanji


def add_word(session, surface, reading, gloss, *categories, by="에이전트", **fields):
    word = Word(surface=surface, reading=reading, source="책", **{"agent_done": True, **fields})
    session.add(word)
    session.add(WordGloss(word=word, position=1, gloss=gloss, written_by="옮겨 적음"))
    session.add_all(WordCategory(word=word, category=category, assigned_by=by) for category in categories)
    session.commit()
    return word


def example(word):
    return {"word": word.id, "surface": word.surface}


def test_list_orders_by_name_and_shows_waiting_suggestions(session, client):
    assert client.get("/api/categories").json() == {"items": [], "suggestions": []}
    school, family, time = categories = [Category(name=name) for name in ("학교", "가족", "시간")]
    session.add_all(categories)
    tomorrow = add_word(session, "明日", "あした", "내일", time, school)
    other = add_word(session, "明日", "あす", "내일", time)
    third = add_word(session, "明日", "みょうにち", "내일")
    morning = add_word(session, "明朝", "みょうちょう", "내일 아침")
    session.add_all([
        SuggestedCategory(name="요리", examples=[example(tomorrow), example(other), example(third)], status="대기"),
        SuggestedCategory(name="교통", examples=[example(tomorrow), example(other), example(third)], status="버림"),
        SuggestedCategory(name="날씨", examples=[example(tomorrow), example(other), example(third)], status="추가함"),
        # 근거가 된 단어가 셋이 안 되는 추천은 쌓여 있기만 하고 보이지 않는다. 같은 단어는 한 번만 센다.
        SuggestedCategory(name="건강", examples=[example(other), example(morning), example(other)], status="대기"),
        SuggestedCategory(name="아침", examples=[example(other), example(morning), example(third)], status="대기"),
    ])
    session.commit()
    body = client.get("/api/categories").json()
    assert body["items"] == [
        {"id": family.id, "name": "가족", "word_count": 0},
        {"id": time.id, "name": "시간", "word_count": 2},
        {"id": school.id, "name": "학교", "word_count": 1},
    ]
    # 대기인 추천만, 들어온 순서로 준다. 표기가 같은 근거는 한 번만 적는다.
    assert [(row["name"], row["examples"]) for row in body["suggestions"]] == [("요리", ["明日"]), ("아침", ["明日", "明朝"])]
    assert set(body["suggestions"][0]) == {"id", "name", "examples"}


def test_add_category(session, client):
    waiting = SuggestedCategory(name="요리", examples=[{"word": 1, "surface": "煮る"}], status="대기")
    session.add_all([Category(name="학교"), waiting])
    session.commit()
    for body in (None, [], {}, {"name": 3}, {"name": "  "}):
        response = client.post("/api/categories", json=body)
        assert (response.status_code, response.json()["code"]) == (400, "invalid"), body
    response = client.post("/api/categories", json={"name": " 학교 "})
    assert (response.status_code, response.json()) == (409, {"code": "conflict", "message": "같은 이름이 있다"})

    response = client.post("/api/categories", json={"name": "  요리 "})
    created = response.json()
    assert response.status_code == 201 and created == {"id": created["id"], "name": "요리", "word_count": 0}
    session.expire_all()
    # 같은 이름의 추천은 추가한 것이 된다. 내가 직접 더한 것이라 단어는 붙지 않는다.
    assert waiting.status == "추가함"
    assert session.scalars(select(WordCategory)).all() == []
    body = client.get("/api/categories").json()
    assert [item["name"] for item in body["items"]] == ["요리", "학교"] and body["suggestions"] == []


def test_detail_sorts_by_reading_and_merges_same_surface(session, client):
    time, other = Category(name="시간"), Category(name="다른 것")
    bright = Kanji(char="明", status="등록")
    session.add_all([time, other, bright])
    morning = add_word(session, "明朝", "みょうちょう", "내일 아침", time, needs_review=True)
    session.add(WordKanji(word=morning, kanji=bright, position=1, reading_type="음독"))
    asu = add_word(session, "明日", "あす", "내일", time)
    ashita = add_word(session, "明日", "あした", "내일(구어)", time, by="나")
    add_word(session, "明日", "みょうにち", "명일", other)
    already = add_word(session, "とっくに", "とっくに", "진작에", time)
    katakana = add_word(session, "テスト", "テスト", "시험", time, agent_done=False)

    body = client.get(f"/api/categories/{time.id}").json()
    assert (body["id"], body["name"], body["word_count"]) == (time.id, "시간", 5)
    # 읽기의 가나 순이다. 가타카나는 히라가나로 보고 놓는다. 표기가 같은 단어는 이 카테고리에 있는 읽기만 한 칸에 합친다.
    assert [(cell["surface"], [reading["id"] for reading in cell["readings"]]) for cell in body["words"]] == [
        ("明日", [ashita.id, asu.id]), ("テスト", [katakana.id]), ("とっくに", [already.id]), ("明朝", [morning.id]),
    ]
    assert body["words"][0]["glosses"] == ["내일(구어)"]
    assert body["words"][1]["processing"] and not body["words"][0]["processing"]
    assert body["words"][3] == {
        "surface": "明朝", "readings": [{"id": morning.id, "reading": "みょうちょう"}], "glosses": ["내일 아침"],
        "kanji": [{"char": "明", "status": "등록"}], "needs_review": True, "processing": False,
    }

    empty = Category(name="빈 것")
    session.add(empty)
    session.commit()
    assert client.get(f"/api/categories/{empty.id}").json() == {
        "id": empty.id, "name": "빈 것", "word_count": 0, "words": [],
    }
    missing = client.get("/api/categories/9999")
    assert (missing.status_code, missing.json()) == (404, {"code": "not_found", "message": "그런 카테고리가 없다"})
    assert client.get("/api/categories/abc").status_code == 400


def test_accepting_a_suggestion_attaches_its_words(session, client):
    meal = Category(name="식사")
    session.add(meal)
    boil = add_word(session, "煮る", "にる", "삶다", meal)
    fry = add_word(session, "焼く", "やく", "굽다")
    gone = add_word(session, "炒める", "いためる", "볶다")
    suggestion = SuggestedCategory(name="요리", examples=[example(boil), example(fry), example(gone)], status="대기")
    session.add(suggestion)
    session.commit()
    session.delete(gone)
    session.commit()

    response = client.post(f"/api/category-suggestions/{suggestion.id}/accept")
    created = response.json()
    assert response.status_code == 200 and created == {"id": created["id"], "name": "요리", "word_count": 2}
    session.expire_all()
    assert suggestion.status == "추가함"
    # 근거가 된 단어가 그 자리에서 붙는다. 붙인 쪽은 에이전트다. 지워진 단어는 건너뛴다.
    assert [(link.word_id, link.assigned_by) for link in session.scalars(
        select(WordCategory).where(WordCategory.category_id == created["id"]).order_by(WordCategory.word_id)
    )] == [(boil.id, "에이전트"), (fry.id, "에이전트")]
    detail = client.get(f"/api/categories/{created['id']}").json()
    assert [cell["surface"] for cell in detail["words"]] == ["煮る", "焼く"]
    assert client.get("/api/categories").json()["suggestions"] == []
    again = client.post(f"/api/category-suggestions/{suggestion.id}/accept")
    assert (again.status_code, again.json()["code"]) == (409, "conflict")
    assert client.post("/api/category-suggestions/9999/accept").status_code == 404
    assert client.post("/api/category-suggestions/x/accept").status_code == 400


def test_accepting_into_an_existing_category_keeps_my_links(session, client):
    # 관리 화면에서 같은 이름의 카테고리를 먼저 만들었을 때다. 있는 것에 붙이고, 내가 붙인 것은 그대로 둔다.
    cooking = Category(name="요리")
    session.add(cooking)
    boil = add_word(session, "煮る", "にる", "삶다", cooking, by="나")
    fry = add_word(session, "焼く", "やく", "굽다")
    suggestion = SuggestedCategory(name="요리", examples=[example(boil), example(fry)], status="대기")
    session.add(suggestion)
    session.commit()
    assert client.post(f"/api/category-suggestions/{suggestion.id}/accept").json() == {
        "id": cooking.id, "name": "요리", "word_count": 2,
    }
    assert [(link.word_id, link.assigned_by) for link in session.scalars(
        select(WordCategory).order_by(WordCategory.word_id)
    )] == [(boil.id, "나"), (fry.id, "에이전트")]


def test_rejecting_a_suggestion(session, client):
    suggestion = SuggestedCategory(name="교통", examples=[], status="대기")
    session.add(suggestion)
    session.commit()
    response = client.post(f"/api/category-suggestions/{suggestion.id}/reject")
    assert response.status_code == 204 and response.content == b""
    session.expire_all()
    assert suggestion.status == "버림"
    assert client.get("/api/categories").json() == {"items": [], "suggestions": []}
    assert session.scalars(select(Category)).all() == []
    assert client.post(f"/api/category-suggestions/{suggestion.id}/reject").status_code == 409
    assert client.post(f"/api/category-suggestions/{suggestion.id}/accept").status_code == 409
    assert client.post("/api/category-suggestions/9999/reject").status_code == 404

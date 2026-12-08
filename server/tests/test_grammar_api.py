"""문법 페이지의 주소 `GET /api/grammar`, `GET /api/grammar/{id}` (39)."""
from yomori.importer.grammar_detail import pattern_hash
from yomori.importer.grammar import item_hash
from yomori.models import Fix, GrammarExample, GrammarItem, GrammarNote

from test_agent_queue import client, clock  # noqa: F401


def make_notes(session):
    note = GrammarNote(file="언어지식/문법/테마별.md", title="테마별", source_hash="h")
    other = GrammarNote(file="언어지식/문법/가.md", title="가", source_hash="h")
    first = GrammarItem(
        note=note, theme="동시발생", position=1, line=2, pattern="〜かたわら", meaning="~하는 한편으로",
        kanji_forms=[{"text": "かたわら", "spelling": "傍ら", "lemma": "傍ら", "lemma_reading": "かたわら",
                      "ruby": [["傍", "かたわ"], ["ら", ""]], "rare": False}],
        furigana=[], detail_hash=pattern_hash("〜かたわら"),
    )
    # 한자 표기를 받은 뒤에 문형이 바뀌었다. 옛 문형의 것은 보이지 않는다.
    second = GrammarItem(
        note=note, theme="동시발생", position=2, line=3, pattern="〜がてら", meaning="~하는 김에",
        kanji_forms=[{"text": "かたがた", "spelling": "旁", "lemma": "旁", "lemma_reading": "かたがた",
                      "ruby": [["旁", "かたがた"]], "rare": True}],
        furigana=[], detail_hash=pattern_hash("〜かたがた"),
    )
    third = GrammarItem(
        note=note, theme="한정", position=3, line=6, pattern="〜を余儀なくされる", meaning="어쩔 수 없이 ~하게 되다",
        kanji_forms=[], furigana=[{"text": "余儀なく", "reading": "よぎなく", "lemma": "余儀ない", "lemma_reading": "よぎない",
                                   "ruby": [["余儀", "よぎ"], ["なく", ""]]}],
        detail_hash=pattern_hash("〜を余儀なくされる"),
    )
    fourth = GrammarItem(note=note, theme="동시발생", position=4, line=4, pattern="〜なり", meaning="~하자마자")
    session.add_all([note, other, first, second, third, fourth])
    session.flush()
    session.add_all([
        Fix(grammar_item_id=first.id, field="뜻", reason="r", note="n", found_by="에이전트"),
        Fix(grammar_note_id=note.id, field="줄", reason="r", note="n", found_by="코드"),
        Fix(grammar_item_id=third.id, field="뜻", reason="r", note="n", found_by="에이전트", status="맞음"),
    ])
    session.commit()
    return note, other


def test_list_of_grammar_notes(session, client):
    note, other = make_notes(session)
    assert client.get("/api/grammar").json() == {"notes": [
        {"id": other.id, "title": "가", "items": 0, "open": 0},
        {"id": note.id, "title": "테마별", "items": 4, "open": 2},
    ]}


def test_grammar_note_in_theme_order(session, client):
    note, _ = make_notes(session)
    body = client.get(f"/api/grammar/{note.id}").json()
    assert (body["id"], body["title"], body["open"]) == (note.id, "테마별", 2)
    assert [(theme["name"], [item["pattern"] for item in theme["items"]]) for theme in body["themes"]] == [
        ("동시발생", ["〜かたわら", "〜がてら", "〜なり"]), ("한정", ["〜を余儀なくされる"]),
    ]
    first, second, fourth = body["themes"][0]["items"]
    assert first == {
        "id": first["id"], "pattern": "〜かたわら", "meaning": "~하는 한편으로", "open": 1,
        "kanji": [{"text": "かたわら", "spelling": "傍ら", "ruby": [["傍", "かたわ"], ["ら", ""]], "rare": False}],
        "furigana": [], "examples": [], "marked": False,
    }
    assert second["kanji"] == [] and fourth["kanji"] == [] and fourth["furigana"] == []
    assert body["themes"][1]["items"][0]["furigana"] == [{"text": "余儀なく", "ruby": [["余儀", "よぎ"], ["なく", ""]]}]


def test_unknown_grammar_note(client):
    response = client.get("/api/grammar/999")
    assert response.status_code == 404 and response.json()["code"] == "not_found"


def add_examples(session, note):
    first = note.items[0]
    now = item_hash(first.pattern, first.meaning)
    rows = [
        GrammarExample(item_id=first.id, sentence="仕事の傍ら。", pieces=[["仕事", "しごと"], ["の", ""], ["傍", "かたわ"], ["ら。", ""]],
                       korean="일하는 한편.", written_by="에이전트", source_hash=now, checked=True),
        GrammarExample(item_id=first.id, sentence="家事のかたわら。", pieces=[["家事", "かじ"], ["のかたわら。", ""]],
                       korean="집안일 한편.", written_by="에이전트", source_hash=now, checked=True, unsure=True,
                       unsure_reason="뜻이 다르다"),
        # 옛 뜻으로 쓴 예문은 보이지 않는다.
        GrammarExample(item_id=first.id, sentence="昔のかたわら。", pieces=[["昔", "むかし"], ["のかたわら。", ""]],
                       korean="옛.", written_by="에이전트", source_hash="old"),
    ]
    session.add_all(rows)
    session.commit()
    return rows


def test_examples_in_the_note(session, client):
    note, _ = make_notes(session)
    good, doubtful, _ = add_examples(session, note)
    first = client.get(f"/api/grammar/{note.id}").json()["themes"][0]["items"][0]
    assert first["examples"] == [
        {"id": good.id, "sentence": "仕事の傍ら。", "pieces": [["仕事", "しごと"], ["の", ""], ["傍", "かたわ"], ["ら。", ""]],
         "korean": "일하는 한편.", "written_by": "에이전트", "unsure": False, "unsure_reason": None,
         "highlights": [[3, 5]]},
        {"id": doubtful.id, "sentence": "家事のかたわら。", "pieces": [["家事", "かじ"], ["のかたわら。", ""]],
         "korean": "집안일 한편.", "written_by": "에이전트", "unsure": True, "unsure_reason": "뜻이 다르다",
         "highlights": [[3, 7]]},
    ]


def test_example_without_the_pattern_has_no_highlight(session, client):
    note, _ = make_notes(session)
    first = note.items[0]
    session.add(GrammarExample(item_id=first.id, sentence="仕事の合間に。", pieces=[["仕事", "しごと"], ["の", ""], ["合間", "あいま"], ["に。", ""]],
                               korean="일하는 틈에.", written_by="나"))
    session.commit()
    example = client.get(f"/api/grammar/{note.id}").json()["themes"][0]["items"][0]["examples"][0]
    assert example["highlights"] == []


def test_confirm_and_delete_an_example(session, client):
    note, _ = make_notes(session)
    good, doubtful, _ = add_examples(session, note)
    response = client.post(f"/api/grammar/examples/{doubtful.id}/confirm")
    assert response.status_code == 200
    assert response.json() == {
        "id": doubtful.id, "sentence": "家事のかたわら。", "pieces": [["家事", "かじ"], ["のかたわら。", ""]],
        "korean": "집안일 한편.", "written_by": "에이전트", "unsure": False, "unsure_reason": None,
        "highlights": [[3, 7]],
    }
    session.expire_all()
    assert (doubtful.unsure, doubtful.unsure_reason, doubtful.checked) == (False, None, True)

    good_id = good.id
    assert client.delete(f"/api/grammar/examples/{good_id}").status_code == 204
    session.expire_all()
    assert session.get(GrammarExample, good_id) is None
    for method in ("post", "delete"):
        path = "/api/grammar/examples/999" + ("/confirm" if method == "post" else "")
        response = getattr(client, method)(path)
        assert response.status_code == 404 and response.json()["code"] == "not_found"

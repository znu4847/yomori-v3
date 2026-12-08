"""메모 정리(08). 넣기가 `memo` 작업을 올리는 것, 모양 검사, 결과 넣기, 메모 주소.

시험의 메모는 손으로 지은 것이다. 실제 노트의 글을 옮기지 않는다.
"""
import json

import pytest
from sqlalchemy import select

from test_agent_queue import add_task, claim, client, clock  # noqa: F401
from test_import_run import notes, write  # noqa: F401
from test_worker import hermes, post, run_worker  # noqa: F401
from yomori.agent import prompts
from yomori.agent.kinds import HANDLERS, OutputError
from yomori.agent.memo import body_head
from yomori.config import get_settings
from yomori.importer.run import run_import
from yomori.models import Category, Kanji, Memo, MemoLink, Run, Task, Word, WordGloss, WordKanji

ORIGINAL = "堅い 튼튼하다\n- 堅い守り\n硬い 단단하다\n"
BODY = (
    "# かたい\n종류: 같은 훈, 다른 한자\n다루는 것: 堅い, 硬い, 難い\n\n"
    "## 한눈에 보기\n| 표기 | 핵심 | 주로 쓰는 대상 | 반대말 |\n| --- | --- | --- | --- |\n"
    "| 堅い | 튼튼하다 | 수비 | 脆い |\n\n## 하나씩\n### 堅い\n튼튼하다.\n- 堅い守り / かたいまもり / 탄탄한 수비\n\n"
    "## 보충한 것\n- 難い: 원본에 없어서 더함\n"
)


def answer(**changes):
    output = {
        "kind": "같은 훈 다른 한자", "words": [],
        "covers": {"kanji": ["堅", "硬", "難"], "words": [{"surface": "堅い", "reading": "かたい"}]},
        "body": BODY, "additions": ["難い: 원본에 없어서 더함"],
    }
    return {**output, **changes}


def memo_task(session, slug="かたい", original=ORIGINAL, **fields):
    memo = session.scalar(select(Memo).where(Memo.slug == slug))
    if memo is None:
        session.add(Memo(slug=slug, original=original))
    return add_task(session, "memo", payload={"slug": slug, "original": original}, target={"memo": [slug]}, **fields)


def send(client, task, output, tokens=100):
    assert claim(client, kinds=["memo"])["task"]["id"] == task.id
    return client.post(f"/api/agent/tasks/{task.id}/result", json={"output": output, "tokens": tokens})


def memo_tasks(session):
    session.expire_all()
    return [(task.input["slug"], task.status) for task in session.scalars(select(Task).where(Task.kind == "memo").order_by(Task.id))]


# 넣기

def test_import_queues_new_and_changed_memos_only(session, notes):
    write(notes, "notes/かたい.md", ORIGINAL)
    write(notes, "notes/明日.md", "明日 あす 내일\n")
    first = run_import(session, get_settings())
    assert first.report["tasks"]["memo"] == 2 and first.finished_at is None
    tasks = list(session.scalars(select(Task).order_by(Task.id)))
    assert [(task.kind, task.input, task.target, task.status, task.origin, task.run_id) for task in tasks] == [
        ("memo", {"slug": "かたい", "original": ORIGINAL}, {"memo": ["かたい"]}, "대기", "넣기", first.id),
        ("memo", {"slug": "明日", "original": "明日 あす 내일\n"}, {"memo": ["明日"]}, "대기", "넣기", first.id),
    ]

    # 같은 폴더로 다시 넣으면 새로 생기지 않는다. 받아 갔거나 끝났거나 실패한 작업이 있어도 그렇다.
    for status in ("대기", "진행 중", "끝남", "실패"):
        tasks[0].status = status
        session.commit()
        again = run_import(session, get_settings())
        assert again.report["tasks"]["memo"] == 0 and again.finished_at is not None
        assert again.report["counts"]["memo"] == {"created": 0, "updated": 0, "skipped": 2}
    assert session.scalars(select(Task)).all() == tasks

    # 원본을 고친 메모만 다시 올라간다. 대기 중이던 옛 작업은 지우고, 받아 간 작업은 둔다.
    tasks[0].status, tasks[1].status = "대기", "진행 중"
    session.commit()
    write(notes, "notes/かたい.md", ORIGINAL + "固い 굳다\n")
    write(notes, "notes/明日.md", "明日 あした 내일\n")
    third = run_import(session, get_settings())
    assert third.report["tasks"]["memo"] == 2 and third.report["counts"]["memo"]["updated"] == 2
    assert [(task.input["original"], task.status, task.run_id) for task in session.scalars(select(Task).order_by(Task.id))] == [
        ("明日 あす 내일\n", "진행 중", first.id),
        (ORIGINAL + "固い 굳다\n", "대기", third.id), ("明日 あした 내일\n", "대기", third.id),
    ]


def test_import_queues_again_when_the_original_is_put_back(session, notes):
    # 원본이 A, B, A로 바뀌면 가장 나중에 올린 작업은 B의 것이다. A의 작업이 끝나 있어도 다시 올린다.
    for original, expected in ((ORIGINAL, 1), (ORIGINAL + "固い 굳다\n", 1), (ORIGINAL, 1), (ORIGINAL, 0)):
        write(notes, "notes/かたい.md", original)
        run = run_import(session, get_settings())
        assert run.report["tasks"]["memo"] == expected
        for task in session.scalars(select(Task).where(Task.status == "대기")):
            task.status = "끝남"
        session.commit()
    assert [task.input["original"] for task in session.scalars(select(Task).order_by(Task.id))] == [
        ORIGINAL, ORIGINAL + "固い 굳다\n", ORIGINAL,
    ]


def test_import_queues_memos_saved_before_the_queue_existed(session, notes):
    # 03이 원본만 저장해 둔 메모(씨앗 자료의 30개)에는 작업이 없다. 지문이 같아도 올린다.
    write(notes, "notes/かたい.md", ORIGINAL)
    run_import(session, get_settings())
    session.execute(Task.__table__.delete())
    session.commit()
    run = run_import(session, get_settings())
    assert run.report["counts"]["memo"]["skipped"] == 1 and run.report["tasks"]["memo"] == 1
    assert memo_tasks(session) == [("かたい", "대기")]


def test_import_leaves_edited_memo_alone(session, notes):
    write(notes, "notes/かたい.md", ORIGINAL)
    run_import(session, get_settings())
    memo = session.scalars(select(Memo)).one()
    task = session.scalars(select(Task)).one()
    memo.kind, memo.body, memo.edited, task.status = "설명", "내가 고친 정리본", True, "끝남"
    session.commit()

    write(notes, "notes/かたい.md", ORIGINAL + "固い 굳다\n")
    run = run_import(session, get_settings())
    session.expire_all()
    # 원본은 새로 저장하고, 정리본은 다시 만들지 않고, 실행 기록에 남긴다.
    assert (memo.original, memo.body) == (ORIGINAL + "固い 굳다\n", "내가 고친 정리본")
    assert run.report["tasks"]["memo"] == 0 and memo_tasks(session) == [("かたい", "끝남")]
    assert run.report["kept_edited"] == [
        {"kind": "memo", "label": "かたい", "note": "원본이 바뀌었다. 정리본은 다시 만들지 않는다"},
    ]
    assert run_import(session, get_settings()).report["kept_edited"] == []


# 모양 검사

@pytest.mark.parametrize("changes, message", [
    ({"kind": "비교"}, "kind는"),
    ({"extra": 1}, "키가"),
    ({"words": [{"surface": "明日", "reading": "あした"}]}, "words의 1번째"),
    ({"words": [{"surface": "明日", "reading": "아시타", "glosses": []}]}, "reading은 가나로만"),
    ({"words": [{"surface": "明 日", "reading": "あした", "glosses": []}]}, "surface는"),
    ({"words": [{"surface": "明\u3000日", "reading": "あした", "glosses": []}]}, "surface는"),
    ({"words": ["明日"]}, "객체가 아니다"),
    ({"words": [{"surface": "明日", "reading": "あした", "glosses": [""]}]}, "빈 뜻"),
    ({"words": [{"surface": "明日", "reading": "あす", "glosses": []}] * 2}, "두 번 나온다"),
    ({"covers": {"kanji": ["堅い"], "words": []}}, "한자 한 글자"),
    ({"covers": {"kanji": [], "words": [{"surface": "堅い"}]}}, "covers의 words의 1번째"),
    ({"covers": {"kanji": []}}, "covers"),
    ({"additions": "難い"}, "additions"),
    ({"additions": [" "]}, "additions에 빈 줄"),
    ({"body": None}, "body를 쓴다"),
    ({"body": "## 한눈에 보기\n"}, "첫 세 줄"),
    ({"body": "# かたい\n다루는 것: 堅い\n종류: 설명\n"}, "첫 세 줄"),
    ({"kind": "단어 자료"}, "body는 null"),
    ({"kind": "단어 자료", "body": None}, "words가 비어"),
])
def test_check_rejects_wrong_shapes(changes, message):
    task = Task(kind="memo", input={"slug": "かたい", "original": ORIGINAL})
    with pytest.raises(OutputError, match=message):
        HANDLERS["memo"].check(task, answer(**changes))


def test_check_accepts_the_shapes_in_the_spec():
    task = Task(kind="memo", input={"slug": "かたい", "original": ORIGINAL})
    HANDLERS["memo"].check(task, answer())
    HANDLERS["memo"].check(task, answer(body="\n# かたい\n\n종류: 설명\n다루는 것: 堅い、硬い\n글"))
    HANDLERS["memo"].check(task, answer(unsure=False))
    HANDLERS["memo"].check(task, answer(words=[{"surface": "明日", "reading": "あす", "glosses": [], "unsure": True}]))
    HANDLERS["memo"].check(task, answer(
        kind="단어 자료", body=None, additions=[], covers={"kanji": [], "words": []},
        words=[{"surface": "明日", "reading": "アス", "glosses": []}],
    ))
    assert body_head(BODY) == ("かたい", "같은 훈, 다른 한자", ["堅い", "硬い", "難い"])


def test_head_labels_are_put_back(session, client):
    # terra가 셋째 줄의 이름을 `daru는 것`이라고 쓰는 일이 잦다. 받아서 형식의 글자로 고쳐 넣는다.
    task = memo_task(session)
    body = BODY.replace("종류: ", "종류：").replace("다루는 것: ", "daru는 것:")
    assert send(client, task, answer(body=body)).status_code == 200
    session.expire_all()
    assert session.scalars(select(Memo)).one().body == BODY


def test_wrong_shape_is_sent_back(session, client):
    task = memo_task(session)
    response = send(client, task, answer(kind="비교"), tokens=70)
    assert response.status_code == 400 and response.json()["code"] == "invalid"
    session.expire_all()
    memo = session.scalars(select(Memo)).one()
    assert (task.status, task.attempts, task.tokens, memo.kind, memo.body) == ("대기", 1, 70, None, None)


# 결과 넣기

def test_result_saves_tidied_memo_and_links_covers(session, client):
    run = Run(report={"counts": {}, "tasks": {"memo": 1}, "kept_edited": []})
    hard = Word(surface="堅い", reading="かたい", source="책", agent_done=False)
    other = Word(surface="堅い", reading="がたい", source="책")
    session.add_all([run, hard, other, Kanji(char="堅", status="등록"), Kanji(char="硬", status="임시")])
    task = memo_task(session, run=run)
    memo = session.scalars(select(Memo)).one()
    # 지난번 정리에서 이어 둔 것과 카드의 링크
    session.add_all([
        MemoLink(memo=memo, word=other, linked_by="다루는 것"),
        MemoLink(memo=memo, kanji=session.scalar(select(Kanji).where(Kanji.char == "堅")), linked_by="카드 링크"),
    ])
    session.commit()

    assert send(client, task, answer()).status_code == 200
    session.expire_all()
    assert (memo.original, memo.kind, memo.body, memo.additions, memo.edited) == (
        ORIGINAL, "같은 훈 다른 한자", BODY, ["難い: 원본에 없어서 더함"], False,
    )
    links = session.scalars(select(MemoLink).order_by(MemoLink.linked_by, MemoLink.id)).all()
    # 단어장에 없는 難과 읽기가 다른 단어에는 잇지 않는다. 임시 한자에는 잇는다. 지난번의 연결은 바뀐다.
    assert [(link.linked_by, str(link.kanji or link.word)) for link in links] == [
        ("다루는 것", "堅"), ("다루는 것", "硬"), ("다루는 것", "堅い かたい"), ("카드 링크", "堅"),
    ]
    # 단어를 옮기지 않은 메모는 단어의 처리 표시를 건드리지 않고, 올린 작업이 없으니 실행 기록이 닫힌다.
    assert (task.status, run.finished_at is not None, hard.agent_done, run.created) == ("끝남", True, False, 0)
    assert run.report["memo_additions"] == [{"memo": "かたい", "additions": ["難い: 원본에 없어서 더함"]}]
    assert "memo_words" not in run.report and run.report["tasks"] == {"memo": 1}

    body = client.get("/api/memos/かたい").json()
    assert body == {
        "slug": "かたい", "kind": "같은 훈 다른 한자", "body": BODY, "original": ORIGINAL,
        "additions": ["難い: 원본에 없어서 더함"],
        "covers": {
            "kanji": [
                {"char": "堅", "status": "등록", "has_review": False},
                {"char": "硬", "status": "임시", "has_review": False},
            ],
            "words": [{
                "surface": "堅い", "readings": [{"id": hard.id, "reading": "かたい"}], "glosses": [],
                "kanji": [], "needs_review": False, "processing": True,
            }],
        },
    }
    assert client.get("/api/kanji/硬").json()["memos"] == [{"slug": "かたい"}]
    assert client.get(f"/api/words/{hard.id}").json()["memos"] == [{"slug": "かたい"}]


def test_result_moves_word_notes_into_words(session, client, notes):
    write(notes, "0001.md", "## 明 밝을 명\n0001\n### 특\n明日 あした 내일\n### 음\nめい\n")
    write(notes, "notes/明日.md", "明日 あす 내일, 명일\n明日 あした\n明日 みょうにち\n勘案 かんあん 감안\n")
    run = run_import(session, get_settings())
    for other in session.scalars(select(Task).where(Task.kind != "memo")):
        other.status = "끝남"
    session.commit()
    task = session.scalars(select(Task).where(Task.kind == "memo")).one()
    tomorrow = session.scalars(select(Word)).one()
    created_before = run.created
    # 넣은 뒤에 카테고리가 생겼다. 옮긴 단어는 카테고리 단계도 거친다.
    session.add(Category(name="시간"))
    session.commit()

    # 단어 자료의 body는 빈 글로 오기도 한다. null로 넣는다.
    output = answer(
        kind="단어 자료", body="", additions=[], covers={"kanji": ["明"], "words": [{"surface": "明日", "reading": "あす"}]},
        words=[
            {"surface": "明日", "reading": "あす", "glosses": ["내일, 명일"]},
            {"surface": "明日", "reading": "あした", "glosses": ["내일", "명일"]},
            {"surface": "明日", "reading": "みょうにち", "glosses": ["내일", "명일"]},
            {"surface": "勘案", "reading": "カンアン", "glosses": ["감안"]},
            {"surface": "説明", "reading": "せつめい", "glosses": []},
        ],
    )
    assert send(client, task, output).status_code == 200
    session.expire_all()
    words = {str(word): word for word in session.scalars(select(Word))}
    memo = session.scalars(select(Memo)).one()
    assert (memo.kind, memo.body, memo.additions) == ("단어 자료", None, [])

    def glosses(word):
        return [(g.gloss, g.written_by) for g in session.scalars(
            select(WordGloss).where(WordGloss.word_id == word.id).order_by(WordGloss.position)
        )]

    # 새 단어는 넣기의 단어와 같은 길을 간다. 출처, 뜻, 품사, 사전 대조, 한자 연결, 임시 한자.
    asu = words["明日 あす"]
    assert (asu.source, asu.source_memo.slug, asu.pos, asu.needs_review, asu.agent_done) == (
        "메모", "明日", "명사, 부사", False, False,
    )
    assert glosses(asu) == [("내일", "옮겨 적음"), ("명일", "옮겨 적음")]
    assert words["勘案 カンアン"].pos == "명사, する동사, 타동사"
    explanation = words["説明 せつめい"]
    assert (explanation.needs_review, explanation.review_note, glosses(explanation)) == (True, "뜻이 없다", [])
    kanji = {row.char: row.status for row in session.scalars(select(Kanji))}
    assert kanji == {"明": "등록", "日": "임시", "勘": "임시", "案": "임시", "説": "임시"}
    assert [(link.kanji.char, link.reading_type) for link in session.scalars(
        select(WordKanji).where(WordKanji.word_id == words["勘案 カンアン"].id).order_by(WordKanji.position)
    )] == [("勘", "음독"), ("案", "음독")]

    # 이미 있는 단어는 새로 만들지 않고, 메모의 뜻을 보태고 뜻 맞추기를 올린다.
    assert len([word for word in words.values() if word.surface == "明日"]) == 3
    assert tomorrow.source == "책" and tomorrow.source_memo is None and not tomorrow.agent_done
    assert glosses(tomorrow) == [("내일", "옮겨 적음"), ("명일", "옮겨 적음")]
    new_tasks = session.scalars(select(Task).where(Task.status == "대기").order_by(Task.id)).all()
    assert all(new.run_id == run.id and new.origin == "넣기" for new in new_tasks)
    by_kind = {new.kind: new for new in new_tasks}
    assert sorted(new.kind for new in new_tasks) == [
        "categorize", "check_words", "kanji_meaning", "merge_glosses", "reading_type", "relate",
    ]
    assert by_kind["merge_glosses"].target == {"word": [tomorrow.id]}
    assert by_kind["merge_glosses"].input == {
        "word": {"surface": "明日", "reading": "あした"},
        "sources": [{"card": "단어장", "glosses": ["내일"]}, {"card": "메모/明日", "glosses": ["내일", "명일"]}],
    }
    check = by_kind["check_words"]
    created = [words[key] for key in ("明日 あす", "明日 みょうにち", "勘案 カンアン", "説明 せつめい")]
    assert check.target == {"word": [word.id for word in created]}
    assert check.input["cards"] == [{"card": 1, "kanji": None, "note": "明日"}]
    assert [row["surface"] for row in check.input["words"]] == ["明日", "明日", "勘案", "説明"]
    assert by_kind["kanji_meaning"].target == {"kanji": ["勘", "案", "説"]}
    assert by_kind["reading_type"].target == {"word": [asu.id, words["明日 みょうにち"].id, explanation.id]}
    # 옮긴 단어는 노트의 단어와 같은 단계를 거친다. 카테고리와 관련 단어의 작업도 여기서 올라간다.
    assert by_kind["categorize"].target == {"word": [word.id for word in created]}
    assert by_kind["categorize"].input["categories"] == ["시간"]
    assert [(row["surface"], row["glosses"]) for row in by_kind["categorize"].input["words"]] == [
        ("明日", ["내일", "명일"]), ("明日", ["내일", "명일"]), ("勘案", ["감안"]), ("説明", []),
    ]
    # 후보가 없는 단어는 올리지 않는다. 함께 옮긴 단어끼리는 뒤의 단어의 후보에만 앞의 단어가 든다.
    assert by_kind["relate"].target == {"word": [asu.id, words["明日 みょうにち"].id]}
    assert [[c["reading"] for c in row["candidates"]] for row in by_kind["relate"].input["words"]] == [
        ["あした"], ["あした", "あす"],
    ]

    # "다루는 것"에는 단어 자료에서 방금 만든 단어도 이어진다. 단어 자료뿐인 메모는 화면에 나오지 않는다.
    assert [str(link.kanji or link.word) for link in session.scalars(select(MemoLink).order_by(MemoLink.id))] == [
        "明", "明日 あす",
    ]
    assert client.get("/api/memos/明日").status_code == 404
    assert client.get("/api/kanji/明").json()["memos"] == []
    assert client.get(f"/api/words/{asu.id}").json()["source_memo"] == "明日"

    # 실행 기록에 만든 것이 남고, 새로 올린 작업이 끝날 때까지 닫히지 않는다.
    session.refresh(run)
    assert run.finished_at is None and run.created == created_before + 4 + 3
    report = run.report
    assert report["counts"]["word"]["created"] == 1 + 4 and report["counts"]["kanji"]["created"] == 2 + 3
    assert report["provisional_kanji"] == ["日", "勘", "案", "説"]
    assert report["tasks"] == {
        "check_words": 2, "reading_type": 2, "merge_glosses": 1, "kanji_meaning": 2, "categorize": 1, "memo": 1, "relate": 1,
        "example": 1, "check_grammar": 0, "grammar_detail": 0, "grammar_example": 0, "check_grammar_example": 0,
    }
    assert report["memo_words"] == [
        {"memo": "明日", "word": "明日 あした", "created": False},
        {"memo": "明日", "word": "明日 あす", "created": True},
        {"memo": "明日", "word": "明日 みょうにち", "created": True},
        {"memo": "明日", "word": "勘案 カンアン", "created": True},
        {"memo": "明日", "word": "説明 せつめい", "created": True},
    ]
    assert {"kind": "word", "id": explanation.id, "label": "説明 せつめい", "note": "뜻이 없다"} in report["needs_review"]


def test_result_replaces_pending_merge_and_skips_known_glosses(session, client):
    word = Word(surface="明朝", reading="みょうちょう", source="책", agent_done=False)
    session.add(word)
    session.add_all(WordGloss(word=word, position=position, gloss=gloss, written_by="옮겨 적음")
                    for position, gloss in enumerate(["내일 아침", "명조"], 1))
    session.commit()
    sources = [{"card": "明", "glosses": ["내일 아침"]}, {"card": "朝", "glosses": ["명조"]}]
    pending = add_task(session, "merge_glosses", target={"word": [word.id]}, payload={
        "word": {"surface": "明朝", "reading": "みょうちょう"}, "sources": sources,
    })
    pending_id = pending.id
    task = memo_task(session, "明朝", "明朝 みょうちょう 내일 아침, (서체) 명조, 다음 날 아침\n")
    output = answer(kind="단어 자료", body=None, additions=[], covers={"kanji": [], "words": []}, words=[
        {"surface": "明朝", "reading": "みょうちょう", "glosses": ["내일 아침", "(서체) 명조", "다음 날 아침"]},
    ])
    assert send(client, task, output).status_code == 200
    session.expire_all()
    # 맞춤 꼴이 같은 뜻은 보태지 않는다. 대기 중이던 맞추기는 카드의 뜻을 지킨 채 메모의 뜻을 더해 다시 올린다.
    assert [g.gloss for g in session.scalars(select(WordGloss).order_by(WordGloss.position))] == [
        "내일 아침", "명조", "다음 날 아침",
    ]
    merge, = session.scalars(select(Task).where(Task.kind == "merge_glosses"))
    assert merge.id != pending_id and merge.input["sources"] == [
        *sources, {"card": "메모/明朝", "glosses": ["내일 아침", "(서체) 명조", "다음 날 아침"]},
    ]
    # 맞추기의 답이 메모의 뜻을 포함해 들어간다.
    merged = {"result": "merged", "glosses": ["내일 아침", "명조", "다음 날 아침"], "note": ""}
    assert claim(client, kinds=["merge_glosses"])["task"]["id"] == merge.id
    assert client.post(f"/api/agent/tasks/{merge.id}/result", json={"output": merged}).status_code == 200
    session.expire_all()
    assert word.agent_done

    # 뜻이 모두 이미 있으면 아무것도 올리지 않는다.
    again = memo_task(session, "明朝", "明朝 みょうちょう 내일 아침, (서체) 명조, 다음 날 아침\n")
    assert send(client, again, output).status_code == 200
    assert session.scalars(select(Task).where(Task.status == "대기")).all() == []


def test_result_does_not_overwrite_edited_or_changed_memo(session, client):
    run = Run(report={"counts": {}, "tasks": {"memo": 2}, "kept_edited": []})
    session.add(run)
    task = memo_task(session, run=run)
    memo = session.scalars(select(Memo)).one()
    memo.kind, memo.body, memo.edited = "설명", "내가 고친 정리본", True
    session.commit()
    assert send(client, task, answer(words=[{"surface": "堅い", "reading": "かたい", "glosses": ["굳다"]}])).status_code == 200
    session.expire_all()
    # 정리본을 고쳐 두었으면 덮지 않고 실행 기록에 남긴다. 단어도 옮기지 않는다.
    assert (memo.kind, memo.body, memo.additions, task.status) == ("설명", "내가 고친 정리본", None, "끝남")
    assert session.scalars(select(Word)).all() == [] and session.scalars(select(MemoLink)).all() == []
    assert run.report["kept_edited"] == [{
        "kind": "memo", "label": "かたい", "note": "에이전트가 정리본을 다시 썼지만, 고쳐 둔 정리본을 덮지 않았다",
    }]

    # 받아 간 사이에 원본이 바뀐 메모에는 옛 원본으로 쓴 정리본을 넣지 않는다.
    memo.edited, memo.body, memo.kind = False, None, None
    stale = memo_task(session, run=run)
    memo.original = ORIGINAL + "固い 굳다\n"
    session.commit()
    assert send(client, stale, answer()).status_code == 200
    session.expire_all()
    assert (memo.kind, memo.body, stale.status) == (None, None, "끝남")


# 메모 주소

def test_memo_endpoint_before_tidying_and_missing(session, client):
    session.add_all([Memo(slug="かたい", original=ORIGINAL), Memo(slug="빈 것", original="")])
    session.commit()
    assert client.get("/api/memos/かたい").json() == {
        "slug": "かたい", "kind": None, "body": None, "original": ORIGINAL, "additions": [],
        "covers": {"kanji": [], "words": []},
    }
    assert client.get("/api/memos/빈 것").json()["original"] == ""
    response = client.get("/api/memos/없는 메모")
    assert response.status_code == 404 and response.json() == {"code": "not_found", "message": "그런 메모가 없다"}


# 작업꾼

def test_memo_uses_the_big_model_and_others_do_not():
    assert prompts.model("memo") == "gpt-5.6-terra"
    # 임시 한자의 음훈도 큰 모델이다(35). 정확도를 먼저 보았다.
    assert prompts.model("kanji_readings") == "gpt-5.6-terra"
    assert {prompts.model(kind) for kind in prompts.INSTRUCTIONS if kind not in ("memo", "kanji_readings")} == {"gpt-5.6-luna"}


def test_worker_runs_a_memo_task(session, client, post, hermes, tmp_path, monkeypatch):
    # 가짜 hermes가 받은 인자를 적어 두게 해서 모델을 본다.
    seen = tmp_path / "args.txt"
    monkeypatch.setenv("FAKE_HERMES_ARGS", str(seen))
    task = memo_task(session)
    add_task(session, "kanji_meaning", target={"kanji": ["叩"]}, payload={"kanji": [{"char": "叩", "korean": ["고"], "words": []}]})
    done, lines = run_worker(post, hermes, kinds=["memo"])
    session.expire_all()
    memo = session.scalars(select(Memo)).one()
    assert done == 1 and task.status == "끝남" and (memo.kind, memo.additions) == ("설명", [])
    assert memo.body.startswith("# かたい\n종류: 설명\n다루는 것: かたい\n")
    args = json.loads(seen.read_text(encoding="utf-8"))
    assert args[args.index("-m") + 1] == "gpt-5.6-terra"
    assert prompts.INSTRUCTIONS["memo"] in args[args.index("-z") + 1]

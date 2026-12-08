import os
import time
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from test_admin import BACKEND_OPTIONS
from yomori.agent import kinds, queue
from yomori.agent.tokens import day_start
from yomori.main import create_app
from yomori import review
from yomori.models import Fix, Intake, Kanji, Run, Task, TokenUse, Word, WordGloss, WordKanji

KST = timezone(timedelta(hours=9))


class Clock:
    def __init__(self):
        self.now = datetime(2026, 11, 30, 10, 0, tzinfo=KST)

    def __call__(self):
        return self.now

    def forward(self, **delta):
        self.now += timedelta(**delta)


@pytest.fixture
def clock(monkeypatch):
    # 09:00은 서버의 시각으로 잰다. 시험은 어느 기계에서 돌려도 같은 시간대에서 본다.
    before = os.environ.get("TZ")
    os.environ["TZ"] = "Asia/Seoul"
    time.tzset()
    clock = Clock()
    monkeypatch.setattr("yomori.api.agent.utc_now", clock)
    yield clock
    if before is None:
        del os.environ["TZ"]
    else:
        os.environ["TZ"] = before
    time.tzset()


@pytest.fixture
def client(database, clock):
    with TestClient(create_app(), backend_options=BACKEND_OPTIONS) as client:
        yield client


def add_task(session, kind="merge_glosses", *, payload=None, target=None, **fields):
    task = Task(kind=kind, input=payload or {}, target=target, origin=fields.pop("origin", "넣기"), **fields)
    session.add(task)
    session.commit()
    return task


def word_with_glosses(session, *glosses, surface="明朝", reading="みょうちょう", **fields):
    word = Word(surface=surface, reading=reading, source="책", **fields)
    session.add(word)
    session.add_all(
        WordGloss(word=word, position=position, gloss=gloss, written_by="옮겨 적음")
        for position, gloss in enumerate(glosses, 1)
    )
    session.commit()
    return word


def merge_task(session, word, **fields):
    payload = {"word": {"surface": word.surface, "reading": word.reading}, "sources": [
        {"card": "明", "glosses": ["내일 아침"]}, {"card": "朝", "glosses": ["내일 아침", "명조"]},
    ]}
    return add_task(session, payload=payload, target={"word": [word.id]}, **fields)


def claim(client, **body):
    response = client.post("/api/agent/tasks/claim", json=body or None)
    assert response.status_code == 200
    return response.json()


MERGED = {"result": "merged", "glosses": ["명조", "내일 아침"], "note": ""}


def test_claim_order_and_empty(session, client, clock):
    assert claim(client) == {"task": None, "wait_seconds": 30, "reason": "empty"}
    word = word_with_glosses(session, "내일 아침", "명조")
    first = merge_task(session, word, created_at=clock.now)
    second = merge_task(session, word, created_at=clock.now + timedelta(seconds=1))
    intake = Intake(surface="勘案", status="진행 중", in_dict=True)
    session.add(intake)
    from_screen = merge_task(session, word, created_at=clock.now + timedelta(seconds=2), origin="화면 입력", intake=intake)
    # 결과를 넣을 줄 모르는 종류는 주지 않고 큐에 둔다.
    later_kind = add_task(session, "no_such_kind", created_at=clock.now - timedelta(days=1))

    got = claim(client)
    assert got == {"task": {"id": from_screen.id, "kind": "merge_glosses", "input": from_screen.input, "mode": "v2",
                            "model": None, "provider": None}}
    assert [claim(client)["task"]["id"] for _ in range(2)] == [first.id, second.id]
    assert claim(client)["reason"] == "empty"
    session.expire_all()
    assert (first.status, first.claimed_at, later_kind.status) == ("진행 중", clock.now, "대기")
    assert client.get("/api/status").json()["queue_length"] == 4


def test_claim_can_ask_for_kinds(session, client):
    merge = add_task(session, "merge_glosses")
    meaning = add_task(session, "kanji_meaning")
    assert claim(client, kinds=["kanji_meaning", "없는 종류"])["task"]["id"] == meaning.id
    assert claim(client, kinds=["kanji_meaning"])["reason"] == "empty"
    assert claim(client)["task"]["id"] == merge.id
    assert client.post("/api/agent/tasks/claim", json={"kinds": "merge_glosses"}).status_code == 400


def test_result_applies_once_and_closes_run(session, client, clock):
    run = Run(report={})
    session.add(run)
    word = word_with_glosses(session, "내일 아침", "명조")
    task = merge_task(session, word, run=run)
    other = merge_task(session, word, run=run)
    assert client.post(f"/api/agent/tasks/{task.id}/result", json={"output": MERGED, "tokens": 5}).status_code == 409
    claim(client)

    clock.forward(seconds=20)
    response = client.post(f"/api/agent/tasks/{task.id}/result", json={"output": MERGED, "tokens": 3300})
    assert (response.status_code, response.json()) == (200, {"status": "끝남"})
    session.expire_all()
    assert [(g.position, g.gloss) for g in session.scalars(
        select(WordGloss).where(WordGloss.word_id == word.id).order_by(WordGloss.position)
    )] == [(1, "명조"), (2, "내일 아침")]
    assert (task.status, task.output, task.tokens, task.finished_at) == ("끝남", MERGED, 3300, clock.now)
    # 같은 단어의 다른 작업이 남아 있으면 단어도 실행 기록도 아직 끝나지 않았다.
    assert (word.agent_done, run.finished_at, run.tokens) == (False, None, 3300)

    # 같은 결과가 두 번 와도 한 번만 넣고 토큰도 한 번만 센다.
    again = client.post(f"/api/agent/tasks/{task.id}/result", json={"output": {"result": "conflict"}, "tokens": 3300})
    assert (again.status_code, again.json()) == (200, {"status": "끝남", "duplicate": True})
    assert client.get("/api/status").json()["tokens_today"] == 3300

    assert claim(client)["task"]["id"] == other.id
    assert client.post(f"/api/agent/tasks/{other.id}/result", json={"output": MERGED, "tokens": 100}).status_code == 200
    session.expire_all()
    assert (word.agent_done, run.finished_at, run.tokens) == (True, clock.now, 3400)
    assert [(use.task_id, use.kind, use.tokens) for use in session.scalars(select(TokenUse).order_by(TokenUse.id))] == [
        (task.id, "merge_glosses", 3300), (other.id, "merge_glosses", 100),
    ]


def test_wrong_shape_three_times_fails(session, client):
    word = word_with_glosses(session, "내일 아침", "명조")
    intake = Intake(surface="明朝", status="진행 중", in_dict=True, word=word)
    session.add(intake)
    task = merge_task(session, word, origin="화면 입력", intake=intake)
    bad_outputs = [
        {"result": "merged", "glosses": ["내일 아침"]},
        {"result": "merged", "glosses": ["다음 날 아침"], "note": ""},
        {"result": "conflict", "glosses": ["명조"], "note": "맞지 않는다"},
    ]
    for attempt, output in enumerate(bad_outputs, 1):
        assert claim(client)["task"]["id"] == task.id
        response = client.post(f"/api/agent/tasks/{task.id}/result", json={"output": output, "tokens": 10})
        assert response.status_code == 400 and response.json()["code"] == "invalid"
        session.expire_all()
        assert (task.attempts, task.status) == (attempt, "대기" if attempt < 3 else "실패")
    assert client.post(f"/api/agent/tasks/{task.id}/result", json={"output": MERGED}).status_code == 409
    assert task.reason.startswith("출력의 모양이 맞지 않는다. conflict이면") and task.finished_at is not None
    # 뜻은 그대로이고, 실패한 시도의 토큰도 센다. 화면 입력은 불가가 되고, 그 줄을 다시 시도하거나 닫을 때까지 단어는 처리 중이다.
    assert [g.gloss for g in session.scalars(select(WordGloss).order_by(WordGloss.position))] == ["내일 아침", "명조"]
    assert client.get("/api/status").json()["tokens_today"] == 30
    assert (word.agent_done, intake.status) == (False, "불가")
    assert intake.reason == "처리하다가 오류가 났다. 단어는 저장되어 있다"
    assert claim(client)["reason"] == "empty"


def test_fail_retries_until_third(session, client):
    task = add_task(session)
    for attempt in (1, 2):
        claim(client)
        response = client.post(f"/api/agent/tasks/{task.id}/fail", json={"reason": "답이 없다", "tokens": 7, "retry": True})
        assert response.json() == {"status": "대기", "attempts": attempt}
    claim(client)
    response = client.post(f"/api/agent/tasks/{task.id}/fail", json={"reason": "답이 없다", "tokens": 7, "retry": True})
    assert response.json() == {"status": "실패", "attempts": 3}
    assert client.post(f"/api/agent/tasks/{task.id}/fail", json={"reason": "또", "retry": True}).status_code == 409
    assert client.get("/api/status").json()["tokens_today"] == 21

    once = add_task(session)
    claim(client)
    response = client.post(f"/api/agent/tasks/{once.id}/fail", json={"reason": "할 수 없다", "retry": False})
    assert response.json() == {"status": "실패", "attempts": 1}
    session.expire_all()
    assert once.reason == "할 수 없다"
    assert client.post("/api/agent/tasks/9999/fail", json={"reason": "x"}).status_code == 404
    assert client.post(f"/api/agent/tasks/{once.id}/fail", json={"retry": True}).status_code == 400
    assert client.post(f"/api/agent/tasks/{once.id}/result", json={"tokens": 1}).status_code == 400
    assert client.post(f"/api/agent/tasks/{once.id}/result", json={"output": {}, "tokens": -1}).status_code == 400


def test_claimed_task_returns_after_ten_minutes(session, client, clock):
    task = add_task(session)
    assert claim(client)["task"]["id"] == task.id
    clock.forward(minutes=9, seconds=59)
    assert claim(client)["reason"] == "empty"
    clock.forward(seconds=2)
    assert claim(client)["task"]["id"] == task.id
    session.expire_all()
    assert (task.attempts, task.status, task.claimed_at) == (1, "진행 중", clock.now)
    # 돌아오지 않는 작업도 세 번째에는 실패로 둔다.
    for _ in range(2):
        clock.forward(minutes=11)
        claim(client)
    session.expire_all()
    assert (task.attempts, task.status) == (3, "실패")
    assert task.reason == "받아 간 뒤 10분 안에 결과가 오지 않았다"


def test_token_limit_pauses_until_nine(session, client, clock, monkeypatch):
    monkeypatch.setenv("YOMORI_TOKEN_LIMIT", "2000")
    monkeypatch.setenv("YOMORI_TOKEN_PAUSE_AT", "1000")
    first, second = add_task(session), add_task(session)
    # 어제 08:59에 쓴 것은 어제의 것이 아니라 그제의 것이다. 오늘 09:00부터 센다.
    session.add(TokenUse(kind="merge_glosses", tokens=5000, used_at=datetime(2026, 11, 30, 8, 59, tzinfo=KST)))
    session.commit()
    assert client.get("/api/status").json() == {
        "tokens_today": 0, "token_limit": 2000, "token_pause_at": 1000, "resets_at": "09:00",
        "queue_length": 2, "paused": False,
    }
    claim(client)
    client.post(f"/api/agent/tasks/{first.id}/fail", json={"reason": "모양", "tokens": 999, "retry": False})
    assert claim(client)["task"]["id"] == second.id
    # 실패한 시도가 쓴 것도 더해 멈춤 선에 닿는다.
    client.post(f"/api/agent/tasks/{second.id}/fail", json={"reason": "모양", "tokens": 1, "retry": True})
    assert claim(client) == {"task": None, "wait_seconds": 300, "reason": "token_limit"}
    status = client.get("/api/status").json()
    assert (status["tokens_today"], status["paused"], status["queue_length"]) == (1000, True, 1)

    clock.now = datetime(2026, 12, 1, 8, 58, tzinfo=KST)
    assert claim(client) == {"task": None, "wait_seconds": 120, "reason": "token_limit"}
    clock.now = datetime(2026, 12, 1, 9, 0, tzinfo=KST)
    assert claim(client)["task"]["id"] == second.id
    assert client.get("/api/status").json()["tokens_today"] == 0


def test_check_words_flags_without_changing(session, client):
    plain = word_with_glosses(session, "공장", surface="工場", reading="こうじょう")
    noted = word_with_glosses(session, "공면", surface="工面", reading="くめん")
    review.suspect(session, noted, "읽기", "사전의 읽기: くめん", found_by="코드")
    session.commit()
    mine = word_with_glosses(session, "공부", surface="工夫", reading="くふう", edited=True)
    rows = [{"ref": ref, "surface": w.surface, "reading": w.reading, "glosses": [], "in_dict": True, "dict_en": []}
            for ref, w in enumerate((plain, noted, mine), 1)]
    task = add_task(
        session, "check_words", payload={"kanji": {"char": "工", "meaning": "장인 공"}, "words": rows},
        target={"kanji": ["工"], "word": [plain.id, noted.id, mine.id]},
    )
    suspect = {"ref": 2, "field": "gloss", "reason": "한국어에서 쓰지 않는 말이다", "suggestion": "융통, 변통"}
    for wrong in (
        {"suspects": [{**suspect, "ref": 4}]}, {"suspects": [{**suspect, "field": "pos"}]},
        {"suspects": [{**suspect, "field": ["gloss"]}]}, {"suspects": [{**suspect, "ref": True}]}, {"suspects": {}}, [],
        {"suspects": [{**suspect, "extra": 1}]}, {"suspects": [{**suspect, "reason": " "}]}, {"suspect": []},
    ):
        claim(client)
        assert client.post(f"/api/agent/tasks/{task.id}/result", json={"output": wrong}).status_code == 400
        session.expire_all()
        task.attempts = 0
        session.commit()
    claim(client)
    output = {"suspects": [suspect, {"ref": 3, "field": "reading", "reason": "장음이 빠졌다", "suggestion": ""}]}
    assert client.post(f"/api/agent/tasks/{task.id}/result", json={"output": output, "tokens": 1}).status_code == 200
    session.expire_all()
    assert (plain.needs_review, plain.review_note, plain.agent_done) == (False, None, True)
    assert noted.review_note == "사전의 읽기: くめん / 뜻: 한국어에서 쓰지 않는 말이다 (제안: 융통, 변통)"
    # 의심은 후보로 남는다. 칸, 그때의 값, 제안, 찾은 쪽이 따로 적힌다.
    assert [(f.field, f.current, f.suggestion, f.reason, f.found_by, f.status) for f in session.scalars(
        select(Fix).where(Fix.word_id == noted.id).order_by(Fix.id)
    )] == [
        ("읽기", "くめん", None, "사전의 읽기: くめん", "코드", "대기"),
        ("뜻", "공면", "융통, 변통", "한국어에서 쓰지 않는 말이다", "에이전트", "대기"),
    ]
    assert session.scalars(select(Fix).where(Fix.word_id == mine.id)).all() == []
    # 내가 고친 단어에는 의심을 붙이지 않는다. 값은 어느 것도 고치지 않는다.
    assert (mine.needs_review, mine.review_note) == (False, None)
    assert [g.gloss for g in session.scalars(select(WordGloss).order_by(WordGloss.id))] == ["공장", "공면", "공부"]


def test_reading_type_fills_only_unknown_links(session, client):
    bag, knock, day = (Kanji(char=char, status="임시") for char in "袋叩日")
    beat = Word(surface="袋叩き", reading="ふくろだたき", source="책")
    today = Word(surface="明日", reading="あした", source="책")
    session.add_all([bag, knock, day, beat, today])
    session.add_all([
        WordKanji(word=beat, kanji=bag, position=1, reading_type="음독", edited=True),
        WordKanji(word=beat, kanji=knock, position=2),
        WordKanji(word=today, kanji=day, position=2),
    ])
    session.commit()
    payload = {"words": [
        {"ref": 1, "surface": "袋叩き", "reading": "ふくろだたき", "kanji": [
            {"char": "袋", "on": ["たい"], "kun": ["ふくろ"]}, {"char": "叩", "on": [], "kun": []}]},
        {"ref": 2, "surface": "明日", "reading": "あした", "kanji": [{"char": "日", "on": [], "kun": []}]},
    ]}
    task = add_task(session, "reading_type", payload=payload, target={"word": [beat.id, today.id]})
    first = {"ref": 1, "types": [{"char": "袋", "type": "훈독"}, {"char": "叩", "type": "훈독"}], "unsure": False}
    second = {"ref": 2, "types": [{"char": "日", "type": "특"}], "unsure": True}
    for wrong in (
        {"words": [first]}, {"words": [first, first]}, {"words": [first, {**second, "types": []}]},
        {"words": [first, {**second, "types": [{"char": "日", "type": "모름"}]}]},
        {"words": [{**first, "types": first["types"][::-1]}, second]}, {"words": [first, {**second, "unsure": "no"}]},
    ):
        claim(client)
        assert client.post(f"/api/agent/tasks/{task.id}/result", json={"output": wrong}).status_code == 400
        session.expire_all()
        task.attempts = 0
        session.commit()
    claim(client)
    assert client.post(f"/api/agent/tasks/{task.id}/result", json={"output": {"words": [second, first]}}).status_code == 200
    session.expire_all()
    assert [link.reading_type for link in session.scalars(select(WordKanji).order_by(WordKanji.id))] == ["음독", "훈독", "특"]
    assert (beat.needs_review, today.needs_review, today.review_note) == (False, True, "읽기 종류를 에이전트가 확신하지 못했다")
    assert beat.agent_done and today.agent_done


def test_merge_keeps_edited_gloss_and_conflict_flags(session, client):
    word = word_with_glosses(session, "내일 아침", "명조")
    mine = WordGloss(word=word, position=3, gloss="내가 쓴 뜻", written_by="옮겨 적음", edited=True)
    session.add(mine)
    task = merge_task(session, word)
    claim(client)
    output = {"result": "merged", "glosses": ["명조"], "note": ""}
    assert client.post(f"/api/agent/tasks/{task.id}/result", json={"output": output}).status_code == 200
    session.expire_all()
    assert [(g.position, g.gloss, g.written_by) for g in session.scalars(
        select(WordGloss).order_by(WordGloss.position)
    )] == [(1, "명조", "옮겨 적음"), (2, "내가 쓴 뜻", "옮겨 적음")]

    conflict = merge_task(session, word)
    claim(client)
    output = {"result": "conflict", "glosses": [], "note": "명조는 서체의 이름이다"}
    assert client.post(f"/api/agent/tasks/{conflict.id}/result", json={"output": output}).status_code == 200
    session.expire_all()
    assert (word.needs_review, word.review_note) == (True, "뜻이 카드마다 다르다: 명조는 서체의 이름이다")
    assert session.scalar(select(WordGloss.gloss).where(WordGloss.position == 1)) == "명조"


def test_kanji_meaning_skips_registered_and_edited(session, client):
    knock = Kanji(char="叩", status="임시")
    pass_ = Kanji(char="峠", status="임시")
    promoted = Kanji(char="説", status="등록", meaning="말씀 설")
    mine = Kanji(char="込", status="임시", meaning="내가 쓴 뜻", edited=True)
    session.add_all([knock, pass_, promoted, mine])
    session.commit()
    payload = {"kanji": [{"char": char, "korean": [], "words": []} for char in "叩峠説込"]}
    task = add_task(session, "kanji_meaning", payload=payload, target={"kanji": list("叩峠説込")})
    answers = [
        {"char": "叩", "meaning": "두드릴  고", "unsure": False}, {"char": "峠", "meaning": "고개", "unsure": True},
        {"char": "説", "meaning": "달랠 세", "unsure": False}, {"char": "込", "meaning": "담을 입", "unsure": False},
    ]
    for wrong in (
        {"meanings": answers[:3]}, {"meanings": answers[::-1]},
        {"meanings": [{**answers[0], "meaning": ""}, *answers[1:]]}, {"meanings": [{"char": "叩"}, *answers[1:]]},
    ):
        claim(client)
        assert client.post(f"/api/agent/tasks/{task.id}/result", json={"output": wrong}).status_code == 400
        session.expire_all()
        task.attempts = 0
        session.commit()
    claim(client)
    assert client.post(f"/api/agent/tasks/{task.id}/result", json={"output": {"meanings": answers}}).status_code == 200
    session.expire_all()
    assert (knock.meaning, knock.needs_review) == ("두드릴 고", False)
    assert (pass_.meaning, pass_.needs_review, pass_.review_note) == ("고개", True, "뜻을 에이전트가 확신하지 못했다")
    assert (promoted.meaning, mine.meaning) == ("말씀 설", "내가 쓴 뜻")


def test_word_detail_stops_processing_when_task_ends(session, client):
    word = word_with_glosses(session, "내일 아침", "명조")
    task = merge_task(session, word)
    assert client.get(f"/api/words/{word.id}").json()["processing"] == {"step": None, "step_index": 0, "status": "진행 중"}
    claim(client)
    client.post(f"/api/agent/tasks/{task.id}/result", json={"output": MERGED, "tokens": 1})
    detail = client.get(f"/api/words/{word.id}").json()
    assert detail["processing"] is None
    assert [gloss["gloss"] for gloss in detail["glosses"]] == ["명조", "내일 아침"]


def test_late_result_after_return_is_refused(session, client, clock):
    task = merge_task(session, word_with_glosses(session, "내일 아침", "명조"))
    claim(client)
    clock.forward(minutes=11)
    # 10분이 지나 누가 claim을 부르면 큐로 돌아간다. 그 뒤에 온 늦은 결과는 받지 않고 토큰도 세지 않는다.
    assert claim(client, kinds=["kanji_meaning"])["reason"] == "empty"
    late = client.post(f"/api/agent/tasks/{task.id}/result", json={"output": MERGED, "tokens": 3000})
    assert late.status_code == 409 and late.json()["code"] == "conflict"
    session.expire_all()
    assert (task.status, task.attempts, task.tokens) == ("대기", 1, 0)
    assert client.get("/api/status").json()["tokens_today"] == 0
    assert [g.gloss for g in session.scalars(select(WordGloss).order_by(WordGloss.position))] == ["내일 아침", "명조"]


def test_unexpected_errors_still_count_tokens_and_attempts(session, client, monkeypatch):
    word = word_with_glosses(session, "내일 아침", "명조")
    task = merge_task(session, word)

    def broken(*_args):
        raise RuntimeError("뜻밖의 오류")

    # 검사가 미처 가리지 못한 값은 모양이 틀린 것으로 다룬다.
    monkeypatch.setitem(kinds.HANDLERS, "merge_glosses", kinds.Handler(broken, kinds.apply_merge_glosses))
    claim(client)
    response = client.post(f"/api/agent/tasks/{task.id}/result", json={"output": MERGED, "tokens": 100})
    assert response.status_code == 400 and "모양을 검사하지 못했다" in response.json()["message"]
    # 넣다가 난 오류는 500이다. 넣던 것은 되돌리고, 토큰과 시도한 수는 남기고, 작업은 큐로 돌아간다.
    monkeypatch.setitem(kinds.HANDLERS, "merge_glosses", kinds.Handler(kinds.check_merge_glosses, broken))
    claim(client)
    response = client.post(f"/api/agent/tasks/{task.id}/result", json={"output": MERGED, "tokens": 200})
    assert (response.status_code, response.json()["code"]) == (500, "server_error")
    session.expire_all()
    assert (task.status, task.attempts, task.tokens, task.output) == ("대기", 2, 300, MERGED)
    assert task.reason.startswith("결과를 넣다가 오류가 났다")
    assert client.get("/api/status").json()["tokens_today"] == 300
    assert [g.gloss for g in session.scalars(select(WordGloss).order_by(WordGloss.position))] == ["내일 아침", "명조"]
    assert not word.agent_done


def test_merge_never_adds_lines_and_skips_changed_words(session, client):
    # 내가 `명조`를 `명조체`로 고쳤다. 답에 `명조`가 있어도 옛 줄을 되살리지 않는다.
    word = word_with_glosses(session, "내일 아침", "명조")
    mine = session.scalar(select(WordGloss).where(WordGloss.gloss == "명조"))
    mine.gloss, mine.edited = "명조체", True
    task = merge_task(session, word)
    claim(client)
    assert client.post(f"/api/agent/tasks/{task.id}/result", json={"output": MERGED}).status_code == 200
    session.expire_all()
    assert [g.gloss for g in session.scalars(select(WordGloss).order_by(WordGloss.position))] == ["내일 아침", "명조체"]

    # 받아 간 사이에 노트가 바뀌어 뜻을 다시 넣은 단어에는 옛 카드의 뜻으로 맞춘 답을 넣지 않는다.
    changed = word_with_glosses(session, "다음 날 아침", reading="みょうあさ")
    stale = merge_task(session, changed)
    claim(client)
    assert client.post(f"/api/agent/tasks/{stale.id}/result", json={"output": MERGED}).json() == {"status": "끝남"}
    session.expire_all()
    assert [g.gloss for g in session.scalars(select(WordGloss).where(WordGloss.word_id == changed.id))] == ["다음 날 아침"]
    assert changed.agent_done


def test_day_starts_at_nine():
    local = datetime(2026, 11, 30, 8, 59, 59).astimezone()
    assert day_start(local) == datetime(2026, 11, 29, 9).astimezone()
    assert day_start(local + timedelta(seconds=1)) == datetime(2026, 11, 30, 9).astimezone()


def test_a_check_queued_before_batching_is_handed_out_in_the_new_shape(session, client):
    old = Task(kind="check_words", status="대기", origin="넣기", target={"kanji": ["工"], "word": [7, 8]}, input={
        "kanji": {"char": "工", "meaning": "장인 공"},
        "words": [{"ref": 1, "surface": "工場", "reading": "こうじょう"}, {"ref": 2, "surface": "工面", "reading": "くめん"}],
    })
    note = Task(kind="check_words", status="대기", origin="넣기", target={"word": [9]}, input={
        "kanji": None, "note": "시간", "words": [{"ref": 1, "surface": "すぐ", "reading": "すぐ"}],
    })
    session.add_all([old, note])
    session.commit()
    handed = [client.post("/api/agent/tasks/claim").json()["task"]["input"] for _ in range(2)]
    assert handed == [{
        "cards": [{"card": 1, "kanji": {"char": "工", "meaning": "장인 공"}}],
        "words": [{"ref": 1, "card": 1, "surface": "工場", "reading": "こうじょう"},
                  {"ref": 2, "card": 1, "surface": "工面", "reading": "くめん"}],
    }, {
        "cards": [{"card": 1, "kanji": None, "note": "시간"}],
        "words": [{"ref": 1, "card": 1, "surface": "すぐ", "reading": "すぐ"}],
    }]
    session.refresh(old)
    assert old.target == {"kanji": ["工"], "word": [7, 8]}

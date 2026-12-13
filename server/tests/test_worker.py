import json
import re
import os
import sys
import time
from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import select

from test_agent_queue import add_task, claim, client, clock, merge_task, word_with_glosses  # noqa: F401
from yomori import worker
from yomori.agent.prompts import COMMON, EXAMPLES, INSTRUCTIONS, build_prompt
from yomori.models import Kanji, Task, TokenUse, WordGloss

FAKE = Path(__file__).parent / "fake_hermes.py"


@pytest.fixture
def hermes(tmp_path, monkeypatch):
    # 가짜 hermes를 실행 파일로 만든다. 무엇을 할지는 FAKE_HERMES로 정한다.
    path = tmp_path / "hermes"
    path.write_text(f"#!{sys.executable}\n{FAKE.read_text(encoding='utf-8')}", encoding="utf-8")
    path.chmod(0o755)
    monkeypatch.setenv("FAKE_HERMES", "ok")
    return str(path)


@pytest.fixture
def post(client):
    def post(path, body):
        response = client.post(f"/api/agent/tasks/{path}", json=body)
        return response.status_code, response.json()
    return post


def run_worker(post, hermes, **options):
    lines = []
    done = worker.work(post, hermes, options.pop("timeout", 30), worker.Stop(), until_empty=True, log=lines.append, **options)
    return done, lines


def test_prompt_order():
    prompt = build_prompt("merge_glosses", {"word": {"surface": "明朝"}})
    example = json.dumps(EXAMPLES["merge_glosses"], ensure_ascii=False)
    assert prompt == f"{COMMON}\n\n{INSTRUCTIONS['merge_glosses']}\n\n출력\n{example}\n\n입력\n" + '{"word":{"surface":"明朝"}}'


def test_worker_claims_and_returns(session, client, post, hermes, monkeypatch):
    monkeypatch.setenv("FAKE_HERMES_TOKENS", "3210")
    word = word_with_glosses(session, "내일 아침", "명조")
    merge = merge_task(session, word)
    session.add_all([Kanji(char="叩", status="임시"), Kanji(char="峠", status="임시")])
    meaning = add_task(session, "kanji_meaning", target={"kanji": ["叩", "峠"]}, payload={"kanji": [
        {"char": "叩", "korean": ["고"], "words": []}, {"char": "峠", "korean": [], "words": []},
    ]})
    done, lines = run_worker(post, hermes)
    assert done == 2 and len(lines) == 3 and lines[-1] == "받을 작업이 없다(empty)"
    assert f"#{merge.id} merge_glosses" in lines[0] and "tokens=3210 끝남" in lines[0]
    session.expire_all()
    assert (merge.status, merge.tokens, meaning.status) == ("끝남", 3210, "끝남")
    assert [g.gloss for g in session.scalars(select(WordGloss))] == ["내일 아침"]
    assert {k.char: (k.meaning, k.needs_review) for k in session.scalars(select(Kanji))} == {
        "叩": ("뜻 고", False), "峠": ("뜻 음", True),
    }
    assert word.agent_done and client.get("/api/status").json()["tokens_today"] == 6420


@pytest.mark.parametrize(("mode", "said"), [
    ("bad", "돌려보냄(400)"), ("text", "답이 JSON이 아니다: 답은 다음과 같습니다"), ("exit", "Hermes가 1로 끝났다. 모델에 닿지 못했다"),
])
def test_three_bad_answers_fail_the_task(session, client, post, hermes, monkeypatch, mode, said):
    monkeypatch.setenv("FAKE_HERMES", mode)
    word = word_with_glosses(session, "내일 아침", "명조")
    task = merge_task(session, word)
    done, lines = run_worker(post, hermes)
    assert done == 3 and all(said in line for line in lines[:3])
    session.expire_all()
    assert (task.status, task.attempts, word.agent_done) == ("실패", 3, True)
    # Hermes가 답을 내지 못한 것(0이 아닌 종료)이 잇달아 세 번이면 작업꾼이 내려간다.
    assert (lines[3] == "Hermes가 잇달아 3번 안 됐다. 까닭을 보고 다시 띄운다") == (mode == "exit")
    # 실패한 시도가 쓴 토큰도 센다.
    assert [use.tokens for use in session.scalars(select(TokenUse))] == [1000, 1000, 1000]
    assert [g.gloss for g in session.scalars(select(WordGloss).order_by(WordGloss.position))] == ["내일 아침", "명조"]


def test_hanging_hermes_is_killed(session, client, post, hermes, monkeypatch):
    monkeypatch.setenv("FAKE_HERMES", "hang")
    task = add_task(session)
    started = time.monotonic()
    done, lines = run_worker(post, hermes, timeout=1, max_tasks=1)
    assert done == 1 and time.monotonic() - started < 10
    # 죽은 Hermes는 사용량 기록을 남기지 않는다. 보낸 글의 길이로 어림해 센다.
    estimate = worker.HERMES_FIXED_TOKENS + len(build_prompt("merge_glosses", {}))
    assert "Hermes가 1초 안에 끝나지 않아 멈췄다" in lines[0] and f"tokens={estimate}" in lines[0]
    session.expire_all()
    assert (task.status, task.attempts, task.tokens) == ("대기", 1, estimate)


def test_worker_waits_at_token_limit_and_resumes_after_nine(session, client, post, hermes, clock, monkeypatch):
    monkeypatch.setenv("YOMORI_TOKEN_PAUSE_AT", "1500")
    tasks = [merge_task(session, word_with_glosses(session, "내일 아침", "명조", reading=reading)) for reading in "あいう"]
    done, lines = run_worker(post, hermes)
    assert done == 2 and lines[-1] == "받을 작업이 없다(token_limit)"
    session.expire_all()
    assert [task.status for task in tasks] == ["끝남", "끝남", "대기"]
    clock.forward(days=1)
    done, lines = run_worker(post, hermes)
    session.expire_all()
    assert done == 1 and tasks[2].status == "끝남"


def test_stop_finishes_current_task_and_kinds_filter(session, client, post, hermes):
    merge = merge_task(session, word_with_glosses(session, "내일 아침", "명조"))
    session.add(Kanji(char="叩", status="임시"))
    for _ in range(2):
        add_task(session, "kanji_meaning", target={"kanji": ["叩"]}, payload={"kanji": [{"char": "叩", "korean": ["고"], "words": []}]})
    stop = worker.Stop()
    lines = []

    def log(line):
        lines.append(line)
        stop.set()  # 첫 작업을 하는 동안 내려가라는 신호가 온 것과 같다

    assert worker.work(post, hermes, 30, stop, kinds=["kanji_meaning"], log=log) == 1
    session.expire_all()
    assert [task.status for task in session.scalars(select(Task).order_by(Task.id))] == ["대기", "끝남", "대기"]
    assert merge.status == "대기"


def test_worker_stops_when_hermes_keeps_failing(session, client, post, hermes, monkeypatch):
    # 한도가 떨어진 동안 큐 전체가 실패로 굳지 않게, 잇달아 세 번 안 되면 내려간다.
    monkeypatch.setenv("FAKE_HERMES", "exit")
    tasks = [add_task(session) for _ in range(5)]
    done, lines = run_worker(post, hermes)
    session.expire_all()
    # 되돌아간 작업은 들어온 순서대로 다시 맨 앞이다. 첫 작업 하나만 실패로 굳고 나머지는 그대로다.
    assert done == 3 and [(task.status, task.attempts) for task in tasks] == [("실패", 3)] + [("대기", 0)] * 4
    assert lines[-1].startswith("Hermes가 잇달아 3번 안 됐다")


def test_result_is_sent_again_when_server_is_away(session, client, post, hermes, monkeypatch):
    # Hermes가 도는 사이 서버가 내려갔다 올라온다. 끝난 작업의 결과와 토큰을 버리지 않고 다시 보낸다.
    task = merge_task(session, word_with_glosses(session, "내일 아침", "명조"))
    away, waits = [0, 0], []

    def flaky(path, body):
        if path.endswith("/result") and away:
            return away.pop(), {"message": "서버에 닿지 않는다"}
        return post(path, body)

    line, answered = worker.handle(claim(client)["task"], flaky, hermes, 30, waits.append)
    assert "끝남" in line and answered and waits == [worker.RESEND_WAIT] * 2
    session.expire_all()
    assert (task.status, task.tokens) == ("끝남", 1000)
    # 끝내 닿지 않으면 그만두고 다음으로 간다. 작업은 10분 뒤 큐로 돌아간다.
    other = merge_task(session, word_with_glosses(session, "내일 아침", "명조", reading="あ"))
    line, _ = worker.handle(claim(client)["task"], lambda path, body: (0, {}), hermes, 30, waits.append)
    session.expire_all()
    assert "돌려보냄(0)" in line and other.status == "진행 중" and len(waits) == 2 + worker.RESEND_TIMES


def test_unknown_kind_and_unreachable_server(session, client, post, hermes):
    assert worker.http_post("http://127.0.0.1:9")("claim", {})[0] == 0
    line, answered = worker.handle({"id": 77, "kind": "no_such_kind", "input": {}}, post, hermes, 5)
    assert "지시문이 없는 종류다" in line and answered
    assert worker.read_tokens(Path(os.devnull)) == 0


def test_fake_hermes_answers_every_kind(hermes, tmp_path):
    # 가짜 hermes가 모든 종류에 모양이 맞는 답을 낸다. 입력은 명세 "에이전트 지시문"의 "입력" 예를 옮긴 agent_inputs.json이다.
    from yomori.agent.kinds import HANDLERS
    import subprocess
    inputs = json.loads((Path(__file__).parent / "agent_inputs.json").read_text(encoding="utf-8"))
    assert set(HANDLERS) == set(INSTRUCTIONS) == set(inputs)
    for kind in HANDLERS:
        task_input = inputs[kind]
        usage = tmp_path / f"{kind}.json"
        done = subprocess.run(
            [hermes, "-z", build_prompt(kind, task_input), "--usage-file", str(usage)],
            capture_output=True, text=True, check=False,
        )
        assert done.returncode == 0, (kind, done.stderr)
        HANDLERS[kind].check(Task(kind=kind, input=task_input), json.loads(done.stdout))


@pytest.mark.parametrize("given, expected", [
    ({}, "120"),
    ({"YOMORI_HERMES_STREAM_IDLE": "90"}, "90"),
    # 운영자가 Hermes의 변수를 직접 주었으면 그것을 따른다
    ({"YOMORI_HERMES_STREAM_IDLE": "90", "HERMES_CODEX_EVENT_STALE_TIMEOUT_SECONDS": "45"}, "45"),
])
def test_hermes_gets_the_stream_idle_threshold(hermes, tmp_path, monkeypatch, given, expected):
    for name in ("YOMORI_HERMES_STREAM_IDLE", "HERMES_CODEX_EVENT_STALE_TIMEOUT_SECONDS"):
        monkeypatch.delenv(name, raising=False)
    for name, value in given.items():
        monkeypatch.setenv(name, value)
    seen = tmp_path / "env"
    monkeypatch.setenv("FAKE_HERMES_ENV", str(seen))
    worker.run_hermes(hermes, "지시문\n입력\n{}", "merge_glosses", 30)
    # 하위 프로세스가 실제로 받은 값이다. 작업꾼 자신의 환경은 바꾸지 않는다
    assert seen.read_text(encoding="utf-8") == expected
    assert os.environ.get("HERMES_CODEX_EVENT_STALE_TIMEOUT_SECONDS") == given.get("HERMES_CODEX_EVENT_STALE_TIMEOUT_SECONDS")

"""토큰의 종류와 가격: 작업꾼이 Hermes의 사용량 파일에서 읽고, 서버가 시도마다 적고, 오늘 쓴 양과 가격을 낸다."""
import json
from datetime import timedelta

import pytest
from sqlalchemy import select

from test_agent_queue import add_task, claim, client, clock, merge_task, word_with_glosses  # noqa: F401
from test_worker import hermes, post, run_worker  # noqa: F401
from yomori import usage, worker
from yomori.models import Run, TokenUse

KINDS = {"input": 1000, "output": 200, "cache_read": 3000, "cache_write": 0, "reasoning": 50}
PRICES = {
    "_source": "시험",
    "models": {
        "gpt-5.6-luna": {"input": 0.2, "cached_input": 0.02, "cache_write": 0.25, "output": 1.2, "free_share": True},
        "gpt-5.6-sol": {"input": 5.0, "cached_input": 0.5, "output": 30.0, "free_share": False},
        "gpt-5.6-terra": {"input": "확인 필요", "cached_input": 0.2, "output": 12.0, "free_share": True},
    },
}


@pytest.fixture
def prices(tmp_path, monkeypatch):
    path = tmp_path / "prices.json"
    path.write_text(json.dumps(PRICES), encoding="utf-8")
    monkeypatch.setenv(usage.PRICES_ENV, str(path))
    return path


@pytest.fixture
def today_clock(clock, monkeypatch):
    monkeypatch.setattr("yomori.api.usage.utc_now", clock)
    return clock


def test_read_usage_sums_main_and_auxiliary(tmp_path):
    # 진짜 Hermes(oneshot `--usage-file`)의 꼴. input_tokens는 캐시를 담은 프롬프트 전체이고 합계는
    # total_including_auxiliary 그대로다. 캐시를 뺀 입력은 합계에서 출력과 캐시를 빼서 셈한다.
    path = tmp_path / "usage.json"
    path.write_text(json.dumps({
        "model": "gpt-5.6-luna", "input_tokens": 3900, "output_tokens": 150, "cache_read_tokens": 3000,
        "cache_write_tokens": 0, "reasoning_tokens": 40, "total_tokens": 4050,
        "auxiliary": {"input_tokens": 100, "output_tokens": 50, "cache_read_tokens": 0, "cache_write_tokens": 0,
                      "reasoning_tokens": 10, "total_tokens": 150},
        "total_including_auxiliary": {"total_tokens": 4200},
    }), encoding="utf-8")
    assert worker.read_usage(path) == (4200, {**KINDS, "model": "gpt-5.6-luna"})
    # 2026-12-14에 시험 서버에서 받은 파일의 값(check_words). Hermes의 세션 기록은 같은 호출을 input 3으로 적었다
    path.write_text(json.dumps({
        "model": "gpt-5.6-luna", "input_tokens": 3804, "output_tokens": 46, "cache_read_tokens": 0,
        "cache_write_tokens": 3801, "reasoning_tokens": 35, "total_tokens": 3850,
        "total_including_auxiliary": {"total_tokens": 3850},
    }), encoding="utf-8")
    assert worker.read_usage(path) == (3850, {
        "input": 3, "output": 46, "cache_read": 0, "cache_write": 3801, "reasoning": 35, "model": "gpt-5.6-luna"})
    # 종류가 없는 예전 꼴이면 합계만
    path.write_text(json.dumps({"total_including_auxiliary": {"total_tokens": 77}}), encoding="utf-8")
    assert worker.read_usage(path) == (77, None)
    path.write_text("[]", encoding="utf-8")
    assert worker.read_usage(path) == (0, None)


def test_worker_reports_kinds_and_model(session, client, post, hermes, monkeypatch):
    monkeypatch.setenv("FAKE_HERMES_TOKENS", "1000")
    task = merge_task(session, word_with_glosses(session, "내일 아침", "명조"))
    done, _ = run_worker(post, hermes)
    assert done == 1
    session.expire_all()
    row = session.scalar(select(TokenUse))
    assert (row.task_id, row.tokens, row.attempt) == (task.id, 1000, 1)
    # 가짜 hermes는 부른 모델과 입력 400, 캐시 읽기 500, 출력 100(추론 50)을 적는다
    assert (row.model, row.input_tokens, row.cache_read_tokens, row.cache_write_tokens, row.output_tokens,
            row.reasoning_tokens) == (task.model, 400, 500, 0, 100, 50)
    assert task.model


def test_old_worker_and_estimate_leave_kinds_empty(session, client):
    first, second = add_task(session), add_task(session)
    claim(client)
    # 종류를 알리지 않는 작업꾼
    assert client.post(f"/api/agent/tasks/{first.id}/fail", json={
        "reason": "x", "tokens": 10, "model": "m", "retry": False}).status_code == 200
    claim(client)
    # 어림이면 종류를 보내도 적지 않는다
    assert client.post(f"/api/agent/tasks/{second.id}/fail", json={
        "reason": "y", "tokens": 20, "estimated": True, "model": "m", "usage": {**KINDS, "model": "n"}}).status_code == 200
    rows = session.scalars(select(TokenUse).order_by(TokenUse.id)).all()
    assert [(row.tokens, row.model, row.input_tokens) for row in rows] == [(10, "m", None), (20, "m", None)]


@pytest.mark.parametrize("bad", [
    [], {"input": 1}, {**KINDS, "output": -1}, {**KINDS, "reasoning": 1.5}, {**KINDS, "model": 3},
    {**KINDS, "input": 1 << 70},
])
def test_bad_usage_is_refused(session, client, bad):
    task = add_task(session)
    claim(client)
    for path, body in (("result", {"output": {}, "tokens": 5}), ("fail", {"reason": "x", "tokens": 5})):
        response = client.post(f"/api/agent/tasks/{task.id}/{path}", json={**body, "usage": bad})
        assert response.status_code == 400 and "usage" in response.json()["message"]
    assert session.scalar(select(TokenUse)) is None


def test_summarize_prices_kinds_and_estimates():
    prices = usage.parse_prices(PRICES)
    # 값이 숫자가 아닌 모델은 단가가 없다. cache_write가 없으면 입력값으로 친다
    assert set(prices) == {"gpt-5.6-luna", "gpt-5.6-sol"} and prices["gpt-5.6-sol"].cache_write == 5.0
    known = usage.Use(4250, "openai/gpt-5.6-luna", {**KINDS, "cache_write": 1000})
    guessed = usage.Use(1_000_000, "gpt-5.6-sol", None)
    unknown = usage.Use(30, "gpt-5.6-terra", dict(KINDS))
    body = usage.summarize([known, guessed, unknown], prices)
    luna = (1000 * 0.2 + 3000 * 0.02 + 1000 * 0.25 + 200 * 1.2) / 1_000_000
    assert body == {
        "tokens": 1_004_280, "input": 2000, "output": 400, "cache_read": 6000, "cache_write": 1000, "reasoning": 100,
        "estimated": True, "cost_usd": round(luna + 5.0, 6), "unpriced_tokens": 30,
    }
    assert usage.summarize([known], None)["cost_usd"] is None
    # 모두 단가가 없으면 $0이 아니라 모른다
    assert usage.summarize([unknown], prices)["cost_usd"] is None
    assert usage.summarize([], prices)["cost_usd"] == 0
    # 무한대 같은 단가는 받지 않는다
    bad = {"models": {"x": {"input": float("inf"), "cached_input": 0, "output": 1}}}
    assert usage.parse_prices(bad) == {}


def test_usage_today(session, client, today_clock, prices):
    run = Run(report={})
    session.add(run)
    session.commit()
    task = add_task(session, run=run, model="gpt-5.6-sol")
    now = today_clock.now  # 2026-11-30 10:00 KST
    columns = {f"{name}_tokens": value for name, value in KINDS.items()}
    session.add_all([
        # 어제 08:59(KST)는 지난 09:00 전이라 세지 않는다
        TokenUse(kind="x", tokens=999, used_at=now - timedelta(hours=1, minutes=1), model="gpt-5.6-luna", **columns),
        TokenUse(task=task, kind="x", tokens=4250, used_at=now, model="gpt-5.6-luna", attempt=1, **columns),
        # 예전 기록: 모델이 비어 작업의 모델(sol)로, 종류를 몰라 어림
        TokenUse(task=task, kind="x", tokens=100_000, used_at=now),
        TokenUse(kind="x", tokens=30, used_at=now, model="local-gemma", **columns),
    ])
    session.commit()
    body = client.get("/api/usage/today").json()
    luna = (1000 * 0.2 + 3000 * 0.02 + 200 * 1.2) / 1_000_000
    sol = 100_000 * 5.0 / 1_000_000
    assert body["since"] == "2026-11-30T09:00:00+09:00" and body["resets_at"] == "2026-12-01T09:00:00+09:00"
    assert body["prices"] is True
    assert (body["tokens"], body["input"], body["estimated"], body["unpriced_tokens"]) == (104_280, 2000, True, 30)
    assert body["cost_usd"] == round(luna + sol, 6)
    assert (body["free_share"]["tokens"], body["free_share"]["cost_usd"], body["free_share"]["estimated"]) == (
        4250, round(luna, 6), False)
    assert (body["paid"]["tokens"], body["paid"]["cost_usd"]) == (100_030, round(sol, 6))
    assert [(row["model"], row["free_share"], row["tokens"]) for row in body["models"]] == [
        ("gpt-5.6-sol", False, 100_000), ("gpt-5.6-luna", True, 4250), ("local-gemma", None, 30)]
    assert body["models"][2]["cost_usd"] is None
    # 하루 한도는 예전처럼 합계만 센다
    assert client.get("/api/status").json()["tokens_today"] == 104_280
    # 넣기의 워크플로 머리에도 그 넣기의 토큰과 가격
    head = client.get(f"/api/imports/{run.id}/workflow").json()["usage"]
    assert (head["tokens"], head["estimated"], head["cost_usd"]) == (104_250, True, round(luna + sol, 6))


def test_usage_today_without_prices(session, client, today_clock, monkeypatch):
    monkeypatch.delenv(usage.PRICES_ENV, raising=False)
    body = client.get("/api/usage/today").json()
    assert (body["tokens"], body["prices"], body["cost_usd"], body["models"]) == (0, False, None, [])

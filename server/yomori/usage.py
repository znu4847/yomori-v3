"""토큰의 종류와 가격. 시도마다 쓴 토큰(`token_use`)을 더해 종류별 합, 모델별 합, 정가 기준 가격을 낸다.

단가표는 설정 파일이다(경로는 환경 변수 `YOMORI_PRICES`, 없으면 가격을 내지 않는다). 모양은
`deploy/prices.example.json`: 모델 이름마다 100만 토큰당 달러 `input`(캐시를 뺀 입력), `cached_input`(캐시 읽기),
`output`, 있으면 `cache_write`(없으면 `input`으로 친다)와 `free_share`(무료 몫에 드는 모델인가)다.
값이 숫자가 아닌 모델(예 "확인 필요")은 가격이 없는 것으로 친다. `_`로 시작하는 열쇠는 설명이다.

종류(입력, 출력, 캐시 읽기·쓰기, 추론)는 작업꾼이 Hermes의 사용량 파일에서 읽어 알린 값이다(`worker.read_usage`).
Hermes의 입력은 캐시를 뺀 것이고 추론은 출력에 들어 있어서, 가격에 추론을 따로 더하지 않는다.
종류를 모르는 기록(0027 전의 기록, 죽인 Hermes의 어림)은 합계를 모두 캐시 없는 입력으로 쳐서 값을 매기고
`estimated`를 켠다. 모델의 단가가 없으면 그 토큰은 `unpriced_tokens`로 따로 센다.
"""
import json
import math
import os
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from yomori.agent.tokens import KINDS, day_start, next_reset
from yomori.models import Task, TokenUse

PRICES_ENV = "YOMORI_PRICES"
MILLION = 1_000_000


@dataclass(frozen=True)
class Price:
    input: float
    cached_input: float
    output: float
    cache_write: float
    free_share: bool


@dataclass(frozen=True)
class Use:
    """기록 한 줄. 종류를 모르면 `kinds`가 None이다."""
    tokens: int
    model: str | None
    kinds: dict[str, int] | None


_cache: tuple[tuple[str, float], dict[str, Price] | None] | None = None


def number(value: Any) -> bool:
    return type(value) in (int, float) and math.isfinite(value) and value >= 0


def parse_prices(data: Any) -> dict[str, Price]:
    models = data.get("models") if isinstance(data, dict) else None
    prices: dict[str, Price] = {}
    for name, entry in (models or {}).items() if isinstance(models, dict) else ():
        if name.startswith("_") or not isinstance(entry, dict):
            continue
        cache_write = entry.get("cache_write", entry.get("input"))
        if not all(number(entry.get(key)) for key in ("input", "cached_input", "output")) or not number(cache_write):
            continue
        prices[name] = Price(
            float(entry["input"]), float(entry["cached_input"]), float(entry["output"]), float(cache_write),
            entry.get("free_share") is True,
        )
    return prices


def load_prices() -> dict[str, Price] | None:
    """단가표. `YOMORI_PRICES`가 없거나 파일을 읽지 못하면 None(가격 없음)이다. 파일이 바뀌면 다시 읽는다."""
    global _cache
    path = os.environ.get(PRICES_ENV, "").strip()
    if not path:
        return None
    try:
        stamp = (path, Path(path).expanduser().stat().st_mtime)
    except OSError:
        return None
    if _cache is not None and _cache[0] == stamp:
        return _cache[1]
    try:
        prices: dict[str, Price] | None = parse_prices(json.loads(Path(path).expanduser().read_text(encoding="utf-8")))
    except (OSError, ValueError):
        prices = None
    _cache = (stamp, prices)
    return prices


def price_of(prices: dict[str, Price], model: str | None) -> Price | None:
    """모델의 단가. 공급자가 붙은 이름(`openai/gpt-5.6-luna`)이면 뒤의 이름으로도 찾는다."""
    if not model:
        return None
    return prices.get(model) or prices.get(model.rsplit("/", 1)[-1])


def cost_of(use: Use, price: Price) -> float:
    if use.kinds is None:
        return use.tokens * price.input / MILLION
    kinds = use.kinds
    return (
        kinds["input"] * price.input + kinds["cache_read"] * price.cached_input
        + kinds["cache_write"] * price.cache_write + kinds["output"] * price.output
    ) / MILLION


def summarize(uses: Iterable[Use], prices: dict[str, Price] | None) -> dict[str, Any]:
    """기록들의 합. `tokens`는 합계(하루 한도가 세는 값), 종류는 종류를 아는 기록만 더한 것이고, 종류를 모르는 기록이
    하나라도 있으면 `estimated`다. `cost_usd`는 정가 기준 달러이고, 단가표가 없거나 모든 토큰이 단가표에 없는
    모델의 것이면 None이다."""
    total = {"tokens": 0, **{name: 0 for name in KINDS}}
    estimated = False
    cost, unpriced = 0.0, 0
    for use in uses:
        total["tokens"] += use.tokens
        if use.kinds is None:
            estimated = True
        else:
            for name in KINDS:
                total[name] += use.kinds[name]
        if prices is not None:
            if (price := price_of(prices, use.model)) is None:
                unpriced += use.tokens
            else:
                cost += cost_of(use, price)
    # 값을 매긴 토큰이 하나도 없으면(모두 단가표에 없는 모델) 가격을 모른다. $0으로 적지 않는다
    priced = prices is not None and not (total["tokens"] > 0 and unpriced == total["tokens"])
    return {
        **total, "estimated": estimated,
        "cost_usd": round(cost, 6) if priced else None,
        "unpriced_tokens": unpriced if prices is not None else None,
    }


def uses_where(session: Session, *conditions: Any) -> list[tuple[int | None, Use]]:
    """(작업의 번호, 기록) 목록. 모델이 비어 있는 예전 기록은 작업의 모델로 채운다."""
    columns = [getattr(TokenUse, column) for column in KINDS.values()]
    rows = session.execute(
        select(TokenUse.task_id, TokenUse.tokens, TokenUse.model, Task.model, *columns)
        .outerjoin(Task, Task.id == TokenUse.task_id).where(*conditions).order_by(TokenUse.id)
    ).all()
    found = []
    for task_id, tokens, model, task_model, *values in rows:
        kinds = None if any(value is None for value in values) else dict(zip(KINDS, values))
        found.append((task_id, Use(tokens, model or task_model, kinds)))
    return found


def by_task(session: Session, task_ids: list[int]) -> dict[int, dict[str, Any]]:
    """작업마다의 합. 기록이 없는 작업은 빠진다."""
    prices = load_prices()
    grouped: dict[int, list[Use]] = {}
    for task_id, use in uses_where(session, TokenUse.task_id.in_(task_ids)):
        grouped.setdefault(task_id, []).append(use)
    return {task_id: summarize(uses, prices) for task_id, uses in grouped.items()}


def of_run(session: Session, run_id: int) -> dict[str, Any]:
    """넣기 하나의 작업들이 쓴 토큰의 합."""
    return summarize((use for _, use in uses_where(session, Task.run_id == run_id)), load_prices())


def today(session: Session, now: datetime) -> dict[str, Any]:
    """오늘(가장 가까운 지난 09:00부터) 쓴 토큰. 전체, 무료 몫 모델분(`free_share`)과 그 밖(`paid`), 모델마다.
    단가표에 없는 모델은 무료 몫인지 모르므로 `paid`에 든다."""
    prices = load_prices()
    start = day_start(now)
    uses = [use for _, use in uses_where(session, TokenUse.used_at >= start)]
    free: list[Use] = []
    paid: list[Use] = []
    for use in uses:
        price = price_of(prices or {}, use.model)
        (free if price is not None and price.free_share else paid).append(use)
    models: dict[str | None, list[Use]] = {}
    for use in uses:
        models.setdefault(use.model, []).append(use)
    return {
        "since": start.isoformat(timespec="seconds"),
        "resets_at": next_reset(now).isoformat(timespec="seconds"),
        "prices": prices is not None,
        **summarize(uses, prices),
        "free_share": summarize(free, prices),
        "paid": summarize(paid, prices),
        "models": [
            {"model": model, "free_share": price.free_share if (price := price_of(prices or {}, model)) else None,
             **summarize(rows, prices)}
            for model, rows in sorted(models.items(), key=lambda item: -sum(use.tokens for use in item[1]))
        ],
    }

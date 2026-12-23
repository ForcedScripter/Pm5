"""Read-only backtest diagnostics. The optional model can prioritize one existing check."""
from __future__ import annotations

import asyncio
import datetime as dt
import json
import math

import httpx
from redis.exceptions import RedisError

from app.core.config import get_settings

CHECKS = {
    "books": "Repeat with recorded two-sided books and size at the best price.",
    "holdout": "Reserve a later period with trades. Keep its outcomes out of model fitting and tuning.",
    "sample": "Collect more unseen trades over different days with the same settings.",
    "loss": "Compare against sitting out, then test the same settings on a separate period.",
    "costs": "Repeat on the same books with higher slippage and latency. Compare fill counts and net results.",
    "sensitivity": "Isolate latency and slippage in separate replays before interpreting any difference.",
    "concentration": "Repeat across separate weeks and compare results after removing each week's best day.",
    "drawdown": "Inspect the largest peak-to-trough loss and repeat with a smaller paper position limit.",
    "repeat": "Freeze the parameters and compare consecutive unseen periods, including losing periods.",
}
FIELDS = ("trades", "net_pnl", "fees", "max_drawdown", "max_drawdown_pct", "active_utc_days",
          "net_without_best_day", "win_rate")


def configured():
    s = get_settings()
    return bool(s.pm5_review_api_key.get_secret_value().strip() and s.pm5_review_model.strip()
                and s.pm5_review_daily_limit)


def aggregates(results):
    """Only fixed keys and finite numbers can cross the provider boundary."""
    split = results.get("split") or {}
    metrics = {"overall": results.get("overall"), "early": split.get("in_sample"), "later": split.get("out_of_sample")}
    if results.get("stress"):
        metrics["stressed_later"] = results["stress"].get("later")
    return {group: {k: round(v, 6) for k in FIELDS if type(v := (m or {}).get(k)) in (int, float)
                    and math.isfinite(v)} for group, m in metrics.items()}


def usd(value):
    return f"{'-' if value < 0 else ''}${abs(value):.2f}"


def local_review(results):
    stats = aggregates(results)
    later = stats["later"]
    checks = []

    def add(code, evidence):
        checks.append({"code": code, "evidence": evidence, "experiment": CHECKS[code]})

    if results.get("legacy_depth") or (results.get("rounds") or {}).get("backfill"):
        add("books", "Some rounds use reconstructed prices or lack size at the best quote.")
    n = later.get("trades", 0)
    net = later.get("net_pnl")
    if not n or net is None:
        add("holdout", "No usable later-period trades. Overall performance cannot validate this run.")
    else:
        days = later.get("active_utc_days")
        if n < 100 or (days is not None and days < 7):
            span = f" over {days} active UTC day(s)" if days is not None else ""
            add("sample", f"Limited evidence from {n} later trades{span}.")
        if net <= 0:
            add("loss", f"Later trades returned {usd(net)} after fees. Sitting out returned $0.")
        fees = later.get("fees", 0)
        if "stressed_later" in stats:
            stressed = stats["stressed_later"]
            count = stressed.get("trades", 0)
            amount = usd(stressed["net_pnl"]) if count and "net_pnl" in stressed else "no fills"
            add("sensitivity", f"Later replay with 5s more delay and 1¢ more slippage gave {amount} "
                f"on {count} trades, versus {usd(net)} on {n}.")
        if fees > 0 and "stressed_later" not in stats:
            add("costs", f"Later fees totaled ${fees:.2f}, or ${fees/n:.3f} per trade.")
        remainder = later.get("net_without_best_day")
        if net > 0 and days and days > 1 and remainder is not None and remainder <= 0:
            add("concentration", f"Removing the best UTC day changes later net from {usd(net)} to {usd(remainder)}.")
        if later.get("max_drawdown", 0) > 0:
            add("drawdown", f"Later closed trades fell ${later['max_drawdown']:.2f} from peak to trough.")
        if net > 0:
            add("repeat", f"Later net was {usd(net)} over {n} trades. A single time split cannot establish stability.")
    return {"checks": checks, "available": configured() and len(checks) > 1}


async def prioritize(results, goal, redis):
    review = local_review(results)
    if not review["available"]:
        return {"status": "disabled"}
    s = get_settings()
    codes = [item["code"] for item in review["checks"]]
    data = {"goal": goal, "metrics": aggregates(results), "experiments": {k: CHECKS[k] for k in codes}}
    schema = {"type": "object", "properties": {"priority": {"type": "string", "enum": codes}},
              "required": ["priority"], "additionalProperties": False}
    body = {
        "model": s.pm5_review_model.strip(), "store": False, "max_completion_tokens": 512,
        "messages": [
            {"role": "system", "content": "Prioritize one paper backtest experiment for the requested goal. "
             "Use later results as primary evidence. Account for biased data, sample size and execution costs. "
             "Choose the check most likely to expose a misleading result."},
            {"role": "user", "content": json.dumps(data)},
        ],
        "response_format": {"type": "json_schema", "json_schema": {
            "name": "research_priority", "strict": True, "schema": schema}},
    }
    # Shared across all users and workers. Count attempts even on timeout. Fail closed without Redis.
    day = dt.datetime.now(dt.UTC).date().isoformat()
    try:
        async with asyncio.timeout(15):
            async with redis.pipeline(transaction=True) as pipe:
                key = f"pm5:review:attempts:{day}"
                count, _ = await pipe.incr(key).expire(key, 172800).execute()
            if count > s.pm5_review_daily_limit:
                return {"status": "limit"}
            async with httpx.AsyncClient(timeout=12, follow_redirects=False, trust_env=False) as client:
                response = await client.post("https://api.openai.com/v1/chat/completions", json=body,
                    headers={"Authorization": "Bearer " + s.pm5_review_api_key.get_secret_value().strip()})
                response.raise_for_status()
                choice = response.json()["choices"][0]
                if choice["finish_reason"] == "stop" and not choice["message"].get("refusal"):
                    answer = json.loads(choice["message"]["content"])
                    for code in codes:
                        if answer == {"priority": code}:
                            return {"status": "ok", "priority": code}
    except (TimeoutError, RedisError, httpx.HTTPError, ValueError, TypeError, IndexError, KeyError, AttributeError):
        pass  # Never expose provider bodies, request headers or raw errors.
    return {"status": "unavailable"}

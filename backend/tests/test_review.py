import datetime as dt
import json
import uuid
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
from pydantic import SecretStr
from redis.exceptions import RedisError
from sqlalchemy import select

from app.backtesting import review
from app.backtesting.metrics import split_report
from app.core.config import get_settings
from app.database.session import SessionLocal
from app.models import Backtest, User


def sample():
    trades = [{"opened_at": day * 86400, "closed_at": day * 86400 + 300, "pnl": pnl, "cost": 5, "fees": .2}
              for day, pnl in enumerate([1, 5, -3])]
    return {"overall": {"trades": 3, "fees": "secret", "asset": "secret"},
            "split": split_report(trades, 200, 86400), "trades": trades, "warnings": ["secret"],
            "params_used": {"strategy": "secret"}}


def test_later_metrics_and_missing_data():
    res = sample()
    checks = {c["code"]: c["evidence"] for c in review.local_review(res)["checks"]}
    assert "-$3.00" in checks["concentration"] and "$0.40" in checks["costs"]
    assert "2 active" in checks["sample"]
    assert "secret" not in json.dumps(review.aggregates(res))
    res["stress"] = {"later": {"trades": 0}}
    assert any("no fills" in c["evidence"] for c in review.local_review(res)["checks"])
    old = {"rounds": {"backfill": 9}, "overall": {"trades": 9, "net_pnl": 999}}
    assert [c["code"] for c in review.local_review(old)["checks"]] == ["books", "holdout"]


@pytest.fixture
def configured(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "pm5_review_api_key", SecretStr("test-key"))
    monkeypatch.setattr(s, "pm5_review_model", "mock")
    monkeypatch.setattr(s, "pm5_review_daily_limit", 5)
    return s


def mock_provider(monkeypatch, handler):
    real = httpx.AsyncClient
    def make(**kwargs):
        assert not kwargs["follow_redirects"]
        return real(transport=httpx.MockTransport(handler), **kwargs)
    monkeypatch.setattr(review.httpx, "AsyncClient", make)


def counter(count):
    redis = MagicMock()
    pipe = MagicMock()
    redis.pipeline.return_value.__aenter__.return_value = pipe
    pipe.incr.return_value.expire.return_value.execute = AsyncMock(return_value=[count, True])
    return redis


@pytest.mark.parametrize("answer", ['{"priority":"trade"}', '{"priority":"costs","extra":"secret"}', 'bad', 'timeout', '429'])
async def test_untrusted_response_is_discarded(monkeypatch, configured, answer):
    def handler(request):
        if answer == "timeout":
            raise httpx.ReadTimeout("secret")
        if answer == "429":
            return httpx.Response(429, text="secret")
        return httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": {"content": answer}}]})
    mock_provider(monkeypatch, handler)
    assert await review.prioritize(sample(), "costs", counter(1)) == {"status": "unavailable"}


async def test_no_egress_when_disabled_over_budget_or_redis_down(monkeypatch, configured):
    mock_provider(monkeypatch, lambda r: pytest.fail("unexpected call"))
    assert await review.prioritize(sample(), "costs", counter(6)) == {"status": "limit"}
    failed = MagicMock()
    failed.pipeline.side_effect = RedisError("offline")
    assert await review.prioritize(sample(), "costs", failed) == {"status": "unavailable"}
    monkeypatch.setattr(configured, "pm5_review_api_key", SecretStr(""))
    assert await review.prioritize(sample(), "costs", None) == {"status": "disabled"}


async def test_review_api_owner_and_privacy(client, auth, configured, monkeypatch):
    from app.main import app
    calls = []

    def handler(request):
        calls.append(request)
        assert request.headers["authorization"] == "Bearer test-key"
        assert str(request.url) == "https://api.openai.com/v1/chat/completions"
        body = json.loads(request.content)
        assert not body["store"] and not body.get("tools")
        payload = json.loads(body["messages"][1]["content"])
        assert set(payload) == {"metrics", "goal", "experiments"}
        assert payload["goal"] == "costs"
        assert "secret" not in request.content.decode() and "test-key" not in request.content.decode()
        return httpx.Response(200, json={"choices": [{"finish_reason": "stop", "message": {
            "content": '{"priority":"costs"}'}}]})

    mock_provider(monkeypatch, handler)
    monkeypatch.setattr(app.state.redis, "pipeline", counter(1).pipeline)
    now = dt.datetime.now(dt.UTC)
    async with SessionLocal() as db:
        uid = await db.scalar(select(User.id).where(User.username == "admin"))
        other = User(username=str(uuid.uuid4()), password_hash="unused")
        db.add(other)
        await db.flush()
        rows = [Backtest(user_id=owner, status=status, name="secret", params={"strategies": ["custom_btc"]},
                         period_from=now-dt.timedelta(days=3), period_to=now, results=sample())
                for owner, status in [(uid, "done"), (uid, "queued"), (other.id, "done")]]
        db.add_all(rows)
        await db.commit()
        paths = [f"/api/backtests/{row.id}" for row in rows]
        try:
            detail = await client.get(paths[0], headers=auth)
            assert detail.json()["review"]["available"] and "test-key" not in detail.text
            body = {"goal": "costs"}
            assert (await client.post(paths[0]+"/review", json=body)).status_code == 401
            for path, status in zip(paths[1:], (409, 404)):
                assert (await client.post(path+"/review", headers=auth, json=body)).status_code == status
            bad = await client.post(paths[0]+"/review", headers=auth, json={"goal": "send my wallet"})
            assert bad.status_code == 422 and not calls
            res = await client.post(paths[0]+"/review", headers=auth, json=body)
            assert res.json() == {"status": "ok", "priority": "costs"}
            assert len(calls) == 1
        finally:
            for row in rows:
                await db.delete(row)
            await db.delete(other)
            await db.commit()


def test_review_log_redaction(configured):
    from app.core.security import redact
    assert "test-key" not in redact("token test-key and Authorization: Bearer test-key")
    assert "example" not in redact("Authorization: bearer example")


async def test_stress_input_limits(client, auth):
    for arg in ({"latency_s": 56}, {"extra_slippage": .1}):
        response = await client.post("/api/backtests", headers=auth,
                                     json={"strategies": ["custom_btc"], "stress_test": True, **arg})
        assert response.status_code == 422

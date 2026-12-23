import asyncio


async def test_backtest_api_runs_and_reports(client, auth):
    r = await client.post("/api/backtests", headers=auth, json={"strategies": ["custom_btc", "constellation"], "days": 30})
    assert r.status_code == 202, r.text
    bid = r.json()["id"]
    for _ in range(100):
        d = (await client.get(f"/api/backtests/{bid}", headers=auth)).json()
        if d["status"] in ("done", "failed"):
            break
        await asyncio.sleep(0.1)
    # the test DB holds a few synthetic rounds; either it ran, or it explains why not, never silently
    assert d["status"] in ("done", "failed")
    if d["status"] == "done":
        assert "overall" in d["results"] and "split" in d["results"] and isinstance(d["results"]["warnings"], list)
    else:
        assert d["error"]
    assert any(b["id"] == bid for b in (await client.get("/api/backtests", headers=auth)).json())
    assert (await client.delete(f"/api/backtests/{bid}", headers=auth)).json()["ok"]


async def test_backtest_validation_and_other_endpoints(client, auth):
    assert (await client.post("/api/backtests", headers=auth, json={"strategies": ["nope"]})).status_code == 422
    assert (await client.post("/api/backtests", headers=auth, json={"strategies": []})).status_code == 422
    cov = (await client.get("/api/data/coverage", headers=auth)).json()
    assert {"settled_rounds", "recorded_rounds", "backfilled_rounds", "spot_bars"} <= set(cov)
    a = (await client.get("/api/analytics?mode=paper", headers=auth)).json()
    assert a["mode"] == "paper" and "overall" in a
    assert (await client.post("/api/backfill", headers=auth, json={"days": 100})).status_code == 422


async def test_backtest_rejects_duplicate_strategies_and_coarse_scalper_history(client, auth):
    for body in ({"strategies": ["custom_btc", "custom_btc"]}, {"strategies": ["odds_scalper"], "fidelity": "backfill"}):
        r = await client.post("/api/backtests", headers=auth, json=body)
        assert r.status_code == 422


async def test_recorded_load_preserves_top_depth_and_legacy_snapshots():
    import datetime as dt

    from app.backtesting.engine import load
    from app.database.session import SessionLocal
    from app.models import Market, MarketSnapshot, MarketToken

    ws = 1750000200
    start = dt.datetime.fromtimestamp(ws, dt.UTC)
    async with SessionLocal() as db:
        market = Market(condition_id="top-test", slug="top-test", asset="btc", question="test", closed=True,
                        winner="UP", window_start=start, window_end=start + dt.timedelta(seconds=300))
        db.add(market)
        await db.flush()
        for side in ("UP", "DOWN"):
            db.add(MarketToken(market_id=market.id, outcome=side, token_id="top-test-" + side))
        for t in (5, 10):
            extra = dict(up_top_usd=3, down_top_usd=7, up_bid_shares=4, down_bid_shares=8) if t == 10 else {}
            db.add(MarketSnapshot(market_id=market.id, ts=start + dt.timedelta(seconds=t), secs_in=t, up_bid=.49,
                                  up_ask=.5, down_bid=.5, down_ask=.51, up_depth=500, down_depth=300, **extra))
        await db.flush()
        data = await load(db, ws, ws + 300, "recorded")
        old, new = data.rounds[0].books
        assert old[5:] == (500, 300)
        assert new[5:] == (3, 7, 4, 8)
        await db.rollback()

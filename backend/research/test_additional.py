import json
import math

import duckdb
import pytest

from research.paired_study import features, read_books, trades
from research.quarter_hour import batches, sources
from research.weather_check import matches, outcome


@pytest.mark.parametrize("title,c,hit", [
    ("-2°C", -2.5, True), ("-3°C or below", -2.5, False), ("14°C", 13.5, True),
    ("14°C or higher", 14.5, True), ("34°F to 35°F", 1, True), ("34-35°F", 2, False),
    ("32°F or below", 0, True), ("32°F or below", .4, False),
])
def test_bucket_rounding(title, c, hit):
    assert matches(title, c) is hit


def test_binary_labels():
    m = {"outcomes": json.dumps(["No", "Yes"]), "outcomePrices": '["0","1"]', "closed": True}
    assert outcome(m) == 1
    with pytest.raises(ValueError):
        outcome(m | {"closed": False})
    with pytest.raises(ValueError):
        outcome(m | {"outcomePrices": '["0.5","0.5"]'})


def test_quarter_hour_inputs():
    assert len(set(sources())) == 326
    assert len({k for b in batches().values() for k in b}) == (51*2 + 61)*96


def test_quarter_hour_variance_and_no_backward_fit():
    pair = ((.55,.54,20,18),(.46,.45,20,15))
    feed = {-10: (100,100,2), 520: (108,103,2)}
    assert features(0, 540, pair, feed, 900)[1] == pytest.approx(4/math.sqrt(34))
    with pytest.raises(ValueError):
        list(trades({}, {}, {}, "xrp", 540, duration=900, fixed_rules=("residual",)))


@pytest.mark.parametrize("duration,age,asset", [(300,180,"btc"), (900,540,"xrp")])
def test_bars_start_before_decision_and_require_matched_outcomes(tmp_path, duration, age, asset):
    with duckdb.connect() as db:
        path = str(tmp_path / "tiny.parquet")
        db.execute("""copy (select to_timestamp(0) market_start_ts, to_timestamp(?) market_end_ts,
               to_timestamp(?) ts, 'id' condition_id, 'Up' winning_outcome, unnest(['Up','Down']) outcome,
               .49::double bid_price, .50::double ask_price, 15 ask_size, 15 bid_size,
               14 ask_size_00, 14 bid_size_00, .49::double bid_price_00, .50::double ask_price_00,
               true book_valid, 10 quote_age_ms, 11 book_age_ms) to ? (format parquet)""",
                   [duration, age-10, path])
        from collections import Counter
        for label in ("Up", "Down"):
            meta = {f"{asset}-updown-{duration//60}m-0": [label, .01, 1, 5, "id"]}
            books, _ = read_books(db, [path], asset, meta, Counter(), 0, 1000, duration, (age,))
            if label == "Up":
                assert books[0, age][0][2] == 14
            else:
                assert not books


def test_v2_excludes_terminal_and_incomplete_minutes():
    import asyncio
    from app.backtesting.token_history import token_minutes

    async def fake(client, url, params):
        assert url == "https://example.org/v2/prices-history"
        assert params == dict(token_id="up", start=600, end=900, bucket_seconds=60)
        return {"data": [{"timestamp": t, "resolution_seconds": size, "price": value}
                         for t, size, value in [(540,60,.3), (720,60,.7), (600,60,.4), (660,60,1),
                                                (720,0,1), (721,0,.999), (840,60,.6), (900,60,.3)]]}
    rows = asyncio.run(token_minutes(fake, None, "https://example.org/", "up", 600, 300))
    assert [(r["ts"].timestamp(), float(r["price"])) for r in rows] == [(660,.4), (780,.7)]

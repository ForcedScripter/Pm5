"""Offline only. See docs/replay-audit.md for the exact datasets and run commands."""
import argparse
import datetime as dt
import json
import zipfile
from collections import defaultdict
from functools import lru_cache
from pathlib import Path

import duckdb
import numpy as np

from app.backtesting.engine import HistData, Round, simulate
from app.schemas import RiskSettings
from app.strategies.ai.features import ASSETS, ArraySource
from app.strategies.ai.training import Model, _assemble, chrono_split
from app.strategies.catalog import defaults, validate_params


class CachedBars(ArraySource):
    @lru_cache(maxsize=600_000)
    def features(self, window_start, now):
        return super().features(window_start, now)


def sources(folder, start, end):
    out = {}
    for a in ASSETS:
        chunks = []
        for path in sorted(folder.glob(f"{a.upper()}USDT-1s-*.zip")):
            with zipfile.ZipFile(path) as z, z.open(path.stem + ".csv") as f:
                bars = np.loadtxt(f, delimiter=",", usecols=(0, 1, 4))
            bars[:, 0] //= 1_000_000  # Binance spot archives in microseconds, open time
            chunks.append(bars[(bars[:, 0] >= start - 3700) & (bars[:, 0] < end)])
        bars = np.concatenate(chunks)
        if len(bars) != end - start + 3700 or not np.all(np.diff(bars[:, 0]) == 1):
            raise ValueError(f"missing or duplicate {a} bars")
        out[a] = CachedBars(*bars.T)
    return out


def load_books(folder, assets, step_ms, current=False):
    fees = json.loads((folder / "metadata.json").read_text())["fees"]
    paths = [str(folder / f"{a}.parquet") for a in assets]
    # step_ms=0 follows the database sampler's nominal 1s/5s cadence.
    # Only simultaneous, two-sided, uncrossed observations. Use size at best price
    # only, never claim the whole 5-cent ladder is available at the best ask.
    db = duckdb.connect(config={"threads": 3})
    rows = db.execute("""
      WITH quotes AS (
        SELECT market_slug, coin, epoch(market_end_at)::bigint - 300 AS ws,
               epoch(captured_at) AS t, outcome, is_winning_outcome AS won,
               best_bid AS bid, best_ask AS ask, bid_sizes[1] AS size,
               ask_sizes[1] * best_ask AS depth
        FROM read_parquet(?)
        WHERE epoch_ms(captured_at) % COALESCE(NULLIF(?, 0), CASE WHEN seconds_to_close >= 180 THEN 1000 ELSE 5000 END) = 0 AND seconds_to_close > 0 AND seconds_to_close <= 300
          AND NOT crossed AND best_bid > 0 AND best_bid < best_ask AND best_ask < 1
          AND bid_sizes[1] > 0 AND ask_sizes[1] > 0
      )
      SELECT u.market_slug, u.coin, u.ws, u.won, u.t, u.bid, u.ask, d.bid, d.ask,
             u.depth, d.depth, u.size, d.size
      FROM quotes u JOIN quotes d USING (market_slug, t)
      WHERE u.outcome='Up' AND d.outcome='Down' AND u.won != d.won
        AND u.bid + d.bid <= 1.0000001 AND u.ask + d.ask >= 0.9999999
      ORDER BY u.ws, u.coin, u.t
    """, [paths, step_ms])
    markets = {}
    while batch := rows.fetchmany(8192):
        for slug, coin, ws, won, *book in batch:
            winner = "UP" if won else "DOWN"
            if slug not in markets:
                rate, exp = fees[slug]
                if current:
                    rate, exp = (0.05 if coin == "btc" else 0.01), 1
                markets[slug] = Round(slug, coin, ws, winner, "U", "D", rate, exp, "recorded")
            r = markets[slug]
            if r.winner != winner or (r.books and r.books[-1][0] >= book[0]):
                raise ValueError(f"inconsistent data for {slug}")
            r.books.append(tuple(book))
    db.close()
    return list(markets.values())


def fit(rounds, srcs, split):
    train = [r for r in rounds if r.ws + 600 <= split]
    if len({r.ws for r in train}) < 40:
        return None
    quotes = {r.id: [(b[0], b[2], b[4]) for b in r.books] for r in train}
    ds = _assemble(train, srcs, quotes)
    tr, va, _ = chrono_split(ds, (0.8, 0.2))
    if len(set(ds.y[tr])) < 2:
        return None
    return "walk-forward", Model("logreg").fit(ds.X[tr], ds.y[tr], ds.X[va], ds.y[va])


def variants():
    for key in ("constellation", "custom_btc", "custom_eth", "mean_reversion", "pocket_aces", "ai_strat", "odds_scalper"):
        yield key, key, {}
    # Fixed hypotheses, evaluated independently. No threshold search.
    single = {"dca": {"mode": "off"}, "max_spread": 0.01}
    yield "late_momentum", "custom_btc", {**single, "window": {"first_check_s": 150, "last_entry_s": 210},
                                         "up_threshold": 0.04, "down_threshold": 0.04, "entry_high": 0.80}
    yield "single_aces", "pocket_aces", single
    yield "confirmed_bounce", "odds_scalper", {"reversal_cents": 2, "confirm_s": 2, "max_entry_spread": 0.01}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--current", action="store_true", help="December 23 fee scenario on the same observations")
    parser.add_argument("--multi", action="store_true")
    parser.add_argument("--baseline", action="store_true", help="compare the original implementation without scalping")
    parser.add_argument("--edge-plan", action="store_true", help="use with the separate edge-plan checkout on PYTHONPATH")
    parser.add_argument("--scalper-only", action="store_true")
    args = parser.parse_args()
    step = (1000 if args.multi else 250) if args.scalper_only else 0
    rounds = load_books(args.folder, ASSETS if args.multi else ["btc"], step, args.current)
    windows = sorted({r.ws for r in rounds})
    srcs = {} if args.scalper_only else sources(args.folder, windows[0], windows[-1] + 300)
    data = HistData(rounds, srcs, [(r.ws + 600, r.asset, r.winner) for r in rounds], 0.005)
    split = windows[int(0.7 * len(windows))]
    print(json.dumps(dict(fees="dec23" if args.current else "gamma", markets=len(rounds), windows=len(windows), snapshots=sum(len(r.books) for r in rounds),
                          step_ms=step or "1000 then 5000", split=split, first=windows[0], last=windows[-1])), flush=True)
    predictor = None if args.scalper_only or args.edge_plan else fit(rounds, srcs, split)
    candidates = variants()
    if args.edge_plan:
        candidates = ((k, k, {}) for k in ("twap_lock", "binance_lead", "constellation", "pocket_aces", "custom_btc"))
    for name, key, overrides in candidates:
        if (key == "odds_scalper") != args.scalper_only or (args.baseline and overrides):
            continue
        if (key == "custom_eth" and not args.multi) or (key == "ai_strat" and predictor is None):
            continue
        cfg = validate_params(key, defaults(key) | overrides)
        for latency, slip in ([(2, 0)] if args.baseline else [(2, 0), (5 if args.scalper_only else 7, 0.01)]):
            result = simulate(data, [key], {key: cfg}, RiskSettings().model_dump(), 200, latency, slip, predictor)
            trades = result["trades"]
            if len(trades) != result["overall"]["trades"]:
                raise ValueError("trade output truncated")
            oos = [t for t in trades if t["round"] >= split]
            daily = defaultdict(float)
            for t in trades:
                day = dt.datetime.fromtimestamp(t["round"], dt.UTC).date().isoformat()
                daily[day] += t["pnl"]
            print(json.dumps(dict(name=name, latency=latency, slip=slip, trades=len(trades),
                                  pnl=sum(t["pnl"] for t in trades), fees=sum(t["fees"] for t in trades),
                                  dd=result["overall"].get("max_drawdown"), oos_n=len(oos),
                                  oos_pnl=sum(t["pnl"] for t in oos), daily=daily,
                                  counts=result["counts"], blocks=result["risk_blocks"])), flush=True)


if __name__ == "__main__":
    main()

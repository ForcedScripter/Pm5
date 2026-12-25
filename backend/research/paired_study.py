"""Offline, fixed-design comparison. See docs/independent-study.md."""
import argparse
import csv
import json
import math
from collections import Counter, defaultdict
from pathlib import Path

import duckdb
import numpy as np
from sklearn.linear_model import LogisticRegression

from app.execution.fees import taker_fee
from research.paired_data import ASSETS, DAY, EARLY, END, START, inputs, verify

FIT_END = START + 15 * DAY
TEST = START + 30 * DAY
CLOCKS = (180, 240)
SHARES = 10
RATES = {"btc": .05, "eth": .01, "sol": .01, "xrp": .01}
RULES = ("favorite", "contrarian", "depth", "trend", "fair", "residual")
SCENARIOS = {"archive": (10, 0), "normal": (10, 0), "stress": (20, .01)}
EPS = 1e-9


def files(folder, prefix, earlier):
    return [str(folder / name) for name, _ in inputs(earlier) if name.startswith(prefix)]


def oracle(db, folder, asset, earlier=False):
    # Never infer the start from the winner. Use the last preceding bar as a proxy.
    src = files(folder, f"chainlink.{asset}_", earlier)
    return oracle_from_files(db, src)


def oracle_from_files(db, src):
    rows = db.execute("""
        with x as (
          select epoch(ts)::bigint t, price, twap_60s, event_lag_ms,
                 price - lag(price) over (order by ts) as change
          from read_parquet(?)
        )
        select t,price,twap_60s,event_lag_ms,stddev_samp(change) over w,count(change) over w
        from x window w as (order by t range between 3590 preceding and current row)
        """, [src]).fetchall()
    return {t: (p, ref, vol) for t, p, ref, lag, vol, n in rows
            if p and ref and vol and vol > 0 and n >= 330 and lag is not None and 0 <= lag < 10000}


def observations(db, folder, asset, records, counts, earlier=False):
    data = files(folder, f"polymarket.{asset}.5m_", earlier)
    return read_books(db, data, asset, records, counts, EARLY if earlier else START,
                      START if earlier else END, 300, CLOCKS)


def read_books(db, data, asset, records, counts, start, end, duration, clocks):
    if duration not in (300, 900):
        raise ValueError("unsupported window")
    ages = [age+offset for age in clocks for offset in (-10, 0, 10)]
    # ts is a bar START. The quote becomes available at ts + 10 seconds.
    rows = db.execute("""
        with ticks as (
          select epoch(market_start_ts)::bigint ws, epoch(ts)::bigint + 10 - ws as age,
                 condition_id, winning_outcome, outcome, bid_price b, ask_price a,
                 least(ask_size,ask_size_00) as depth, least(bid_size,bid_size_00) as demand,
                 coalesce(book_valid and quote_age_ms between 0 and 2000 and book_age_ms between 0 and 2000
                   and bid_price=bid_price_00 and ask_price=ask_price_00 and bid_price>0
                   and ask_price>bid_price and ask_price<1 and ask_size>0 and bid_size>0
                   and ask_size_00>0 and bid_size_00>0, false) as valid
          from read_parquet(?) where epoch(market_end_ts)-epoch(market_start_ts)=?
            and epoch(market_start_ts)>=? and epoch(market_start_ts)<?
            and epoch(ts)-epoch(market_start_ts) in (select unnest(?))
        )
        select u.ws, u.age, u.condition_id, u.winning_outcome, d.winning_outcome,
               u.valid and d.valid, u.a,u.b,u.depth,u.demand,d.a,d.b,d.depth,d.demand
        from ticks u join ticks d using(ws,age,condition_id)
        where u.outcome='Up' and d.outcome='Down' order by u.ws,u.age
        """, [data, duration, start, end, ages]).fetchall()
    books, labels = {}, {}
    for ws, age, cid, w1, w2, valid, ua, ub, us, ud, da, dbid, ds, dd in rows:
        m = records.get(f"{asset}-updown-{duration//60}m-{ws}")
        if not m or m[4] != cid or m[0] not in ("Up", "Down") or m[2] != 1 or m[3] > SHARES:
            counts["missing_metadata_rows"] += 1
            continue
        if w1 != m[0] or w2 != m[0]:
            counts["winner_disagreement_rows"] += 1
            continue
        labels[ws] = (m[0] == "Up", m[1])
        if not valid:
            counts["invalid_rows"] += 1
            continue
        if (ws, age) in books:
            raise ValueError("duplicate quote")
        counts["valid_rows"] += 1
        if min(us/ua, ds/da) >= SHARES and ua+da+RATES[asset]*(ua*(1-ua)+da*(1-da)) < 1-EPS:
            counts["paired_discount_rows"] += 1
        if ua+da < 1-EPS or ub+dbid > 1+EPS:
            counts["crossed_rows"] += 1
            continue
        books[ws, age] = ((ua, ub, us, ud), (da, dbid, ds, dd))
    counts["markets"] = len(labels)
    counts.setdefault("paired_discount_rows", 0)
    return books, labels


def features(ws, age, pair, feed, duration=300):
    start, latest = feed.get(ws-10), feed.get(ws+age-20)
    if not start or not latest:
        return None
    (ua, ub, _, ud), (da, db, _, dd) = pair
    if max(ua-ub, da-db) > .02+EPS:
        return None
    # Diffusion approximation to the variance of a future 60s average in ten-second units.
    # At 240s the last usable observation is still before the final averaging interval.
    z = (latest[0] - start[1]) / (latest[2] * math.sqrt((duration-age+20-40)/10))
    mid = (ua+ub+2-da-db)/4
    imbalance = (ud/ub-dd/db) / (ud/ub+dd/db)
    return (math.log(mid/(1-mid)), max(-5, min(z, 5)), imbalance)


def choose(rule, x, pair, rate, fitted):
    logit, z, imbalance = x
    if rule in ("favorite", "contrarian"):
        if abs(logit) < math.log(.55/.45):
            return None
        return int((logit < 0) != (rule == "contrarian"))
    if rule == "depth":
        return int(imbalance < 0) if abs(imbalance) >= .50 else None
    if rule == "trend":
        return int(z < 0) if abs(z) >= .5 else None
    p = .5*(1+math.erf(z/math.sqrt(2))) if rule == "fair" else fitted
    edges = [q - a - taker_fee(1, a, rate) for q, (a, *_) in zip((p, 1-p), pair)]
    return int(edges[1] > edges[0]) if max(edges) >= .03 else None


def eligible(book):
    return .12 <= book[0] <= .90 and book[2] >= SHARES * book[0] - EPS


def fill(book, future, slip):
    if future is None:
        return None
    a, _, size, _ = future
    price = round(a + slip, 6)
    if price > book[0]+.02+EPS or size < SHARES*a-EPS or a*SHARES < 1-EPS:
        return None
    return price


def trades(books, labels, feed, asset, age, earlier=False, duration=300, fixed_rules=None):
    x = {ws: features(ws, age, books[ws, age], feed, duration) for ws in labels if (ws, age) in books}
    x = {ws: vec for ws, vec in x.items() if vec is not None}
    if fixed_rules is not None:
        if not set(fixed_rules).issubset(set(RULES) - {"residual"}):
            raise ValueError("fixed checks require a rule without a fitted model")
        rules = fixed_rules
        times = sorted(x)
        predictions = [None] * len(times)
    elif earlier:
        # Only the frozen non-ML candidates. Exclude Oct 3-6 BTC already used in the first audit.
        rules = ("favorite", "trend") if asset == "eth" else ("contrarian",)
        times = sorted(t for t in x if asset != "btc" or not START-29*DAY <= t < START-25*DAY)
        predictions = [None] * len(times)
    else:
        rules = RULES
        # Embargo five minutes after market close. No updates after fitting.
        train = [ws for ws in x if ws+duration+300 <= FIT_END]
        model = LogisticRegression(C=1, max_iter=500).fit([x[t] for t in train], [labels[t][0] for t in train])
        times = sorted(t for t in x if t >= FIT_END)
        predictions = model.predict_proba([x[t] for t in times])[:, 1]
    for ws, prob in zip(times, predictions):
        pair = books[ws, age]
        for rule in rules:
            side = choose(rule, x[ws], pair, RATES[asset], prob)
            if side is None or not eligible(pair[side]):
                continue
            winner, archived = labels[ws]
            for scenario, (delay, slip) in SCENARIOS.items():
                rate = archived if scenario == "archive" else RATES[asset]
                future = books.get((ws, age+delay))
                price = fill(pair[side], future[side] if future else None, slip)
                fee = round(taker_fee(SHARES, price, rate), 5) if price is not None else 0
                pnl = SHARES*(int(winner == (side == 0))-price)-fee if price is not None else None
                yield (asset, age, rule, scenario, ws, pnl, fee)


def score(rows, start, end):
    daily = np.zeros((end-start)//DAY)
    curve = [0.]
    fees = wins = 0
    for ws, pnl, fee in rows:
        if pnl is None:
            continue
        daily[(ws-start)//DAY] += pnl
        curve.append(curve[-1]+pnl)
        fees += fee
        wins += pnl > 0
    # Resample days together, including days with zero accepted trades.
    sims = np.random.default_rng(42).choice(daily, size=(10000, len(daily))).sum(axis=1)
    lo, hi = np.quantile(sims, [.025, .975])
    fills = len(curve)-1
    # Each winning contract pays one dollar. Fixed share count makes these ratios comparable.
    cost = SHARES*wins-curve[-1]
    return dict(signals=len(rows), fills=fills, wins=wins, net=curve[-1], fees=fees, cost=cost,
                win_rate=wins/fills if fills else None, breakeven=cost/(SHARES*fills) if fills else None,
                drawdown=max(np.maximum.accumulate(curve)-curve), worst_day=min(daily),
                positive_days=int(sum(daily > EPS)), without_best=sum(daily)-max(daily),
                ci_low=lo, ci_high=hi, **{f"week{i//7+1}": sum(daily[i:i+7]) for i in range(0,len(daily),7)})


def rank(rows):
    """No test rows used. Optimize worst of normal and stress P&L with a minimum fill count."""
    groups = defaultdict(dict)
    for row in rows:
        if row["split"] == "validation":
            groups[row["asset"], row["age"], row["rule"]][row["scenario"]] = row
    viable = {k: min(v[n]["net"] for n in ("normal", "stress")) for k, v in groups.items()
              if all(v[n]["fills"] >= 100 for n in ("normal", "stress"))}
    return max(viable, key=viable.get) if viable else None


def study(folder, output):
    meta = verify(folder)
    db = duckdb.connect(config={"threads": 3})
    results, counts = [], {}
    for asset in ASSETS:
        counts[asset] = Counter()
        books, labels = observations(db, folder, asset, meta, counts[asset])
        feed = oracle(db, folder, asset)
        for age in CLOCKS:
            groups = defaultdict(list)
            for _, _, rule, scenario, ws, pnl, fee in trades(books, labels, feed, asset, age):
                groups[rule, scenario, ws >= TEST].append((ws, pnl, fee))
            for rule in RULES:
                for scenario in SCENARIOS:
                    for test, start, end in [(False, FIT_END, TEST), (True, TEST, END)]:
                        m = score(groups[rule, scenario, test], start, end)
                        results.append(dict(asset=asset, age=age, rule=rule, scenario=scenario,
                                            split="test" if test else "validation", **m))
    early_meta = verify(folder, True)
    for asset, age in [("eth", 180), ("btc", 240)]:
        c = counts[asset+"_earlier"] = Counter()
        books, labels = observations(db, folder, asset, early_meta, c, True)
        feed = oracle(db, folder, asset, True)
        groups = defaultdict(list)
        october = EARLY + 30*DAY
        for _, _, rule, scenario, ws, pnl, fee in trades(books, labels, feed, asset, age, True):
            groups[rule, scenario, ws >= october].append((ws, pnl, fee))
        for (rule, scenario, oct_flag), rows in groups.items():
            m = score(rows, october if oct_flag else EARLY, START if oct_flag else october)
            results.append(dict(asset=asset, age=age, rule=rule, scenario=scenario,
                                split="october" if oct_flag else "september", **m))
    db.close()
    selected = rank(results)
    print(json.dumps({"coverage": counts, "validation_candidate": selected}))
    with output.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(dict.fromkeys(k for r in results for k in r)), lineterminator="\n")
        writer.writeheader()
        for r in results:
            writer.writerow({k: round(float(v), 5) if isinstance(v, (float,np.floating)) else v for k,v in r.items()})


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("folder", type=Path)
    ap.add_argument("output", type=Path)
    args = ap.parse_args()
    study(args.folder, args.output)

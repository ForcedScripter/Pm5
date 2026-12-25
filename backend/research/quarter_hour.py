"""Offline SOL and XRP extension of the five-minute protocol, using 15-minute books."""
import argparse
import csv
import datetime as dt
import hashlib
import json
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import time

import duckdb
import httpx

from research.paired_data import BASE, DAY, EARLY, END, START, metadata
from research.paired_study import (FIT_END, TEST, RULES, oracle_from_files, rank,
                                   read_books, score, trades)

REV = "0d41a5474d1c4113888d567ddf02ec47ffc426a7"
ASSETS = ("sol", "xrp")
CLOCKS = (540, 720)


def paths(source, start=START, end=END):
    for t in range(start, end, DAY):
        date = dt.datetime.fromtimestamp(t, dt.UTC)
        yield f"data/{date:%Y-%m-%d}/{source}_{date:%Y%m%d}.v4.10s.parquet"


def batches():
    jobs = [f"{asset}-updown-15m-{t}" for asset in ASSETS for t in range(START, END, 900)]
    past = [f"xrp-updown-15m-{t}" for t in range(EARLY, START, 900)]
    return {f"{sub}/{i}.json": batch[i:i+80] for sub, batch in [("gamma", jobs), ("past", past)]
            for i in range(0, len(batch), 80)}


def sources():
    return [name for asset in ASSETS for prefix in (f"chainlink.{asset}", f"polymarket.{asset}.15m")
            for name in paths(prefix)] + [
                name for prefix in ("chainlink.xrp", "polymarket.xrp.15m")
                for name in paths(prefix, EARLY, START)]


def prepare(folder):
    def fetch(job):
        name, ids = job
        dest = folder/name
        if dest.exists():
            return
        dest.parent.mkdir(parents=True, exist_ok=True)
        for attempt in range(4):
            try:
                data = (metadata(client, ids) if ids else
                        client.get(f"{BASE}/{REV}/{name}").raise_for_status().content)
                temp = dest.with_suffix(".part")
                temp.write_bytes(data)
                temp.replace(dest)
                return
            except (httpx.HTTPError, ValueError):
                if attempt == 3:
                    raise
                time.sleep(2**attempt)

    jobs = dict.fromkeys(sources()) | batches()
    with httpx.Client(timeout=90, follow_redirects=True) as client, ThreadPoolExecutor(6) as pool:
        list(pool.map(fetch, jobs.items()))


def checked(folder):
    expected = json.loads(Path(__file__).with_name("quarter_hashes.json").read_text())
    meta = {}
    for name in sources()+list(batches()):
        content = (folder/name).read_bytes()
        if hashlib.sha256(content).hexdigest() != expected[name]:
            raise ValueError(f"input changed: {name}")
        if name.endswith(".json"):
            meta.update(json.loads(content))
    return meta


def study(folder, output):
    meta = checked(folder)
    results = []
    with duckdb.connect(config={"threads": 3}) as db:
        for asset in ASSETS:
            books_path = [str(folder/n) for n in paths(f"polymarket.{asset}.15m")]
            oracle_path = [str(folder/n) for n in paths(f"chainlink.{asset}")]
            count = Counter()
            books, labels = read_books(db, books_path, asset, meta, count, START, END, 900, CLOCKS)
            feed = oracle_from_files(db, oracle_path)
            print(asset, dict(count))
            for clock in CLOCKS:
                groups = defaultdict(list)
                for _, _, rule, scenario, ws, pnl, fee in trades(books, labels, feed, asset, clock, duration=900):
                    groups[rule, scenario, ws >= TEST].append((ws, pnl, fee))
                for rule in RULES:
                    for scenario in ("normal", "stress"):
                        for test, start, end in [(False, FIT_END, TEST), (True, TEST, END)]:
                            m = score(groups[rule, scenario, test], start, end)
                            results.append(dict(asset=asset, age=clock, rule=rule, scenario=scenario,
                                                split="test" if test else "validation", **m))
        # Check only the XRP candidate with >=100 fills and positive P&L across
        # all four validation/test scenarios. No outcome model or refitting.
        earlier_books = [str(folder/n) for n in paths("polymarket.xrp.15m", EARLY, START)]
        earlier_oracle = [str(folder/n) for n in paths("chainlink.xrp", EARLY, START)]
        count = Counter()
        books, labels = read_books(db, earlier_books, "xrp", meta, count, EARLY, START, 900, CLOCKS)
        feed = oracle_from_files(db, earlier_oracle)
        print("earlier XRP", dict(count))
        october = EARLY + 30*DAY
        groups = defaultdict(list)
        for _, _, _, scenario, ws, pnl, fee in trades(books, labels, feed, "xrp", 540,
                                                       duration=900, fixed_rules=("fair",)):
            groups[scenario, ws >= october].append((ws, pnl, fee))
        for scenario in ("normal", "stress"):
            for later, start, end in [(False, EARLY, october), (True, october, START)]:
                m = score(groups[scenario, later], start, end)
                results.append(dict(asset="xrp", age=540, rule="fair", scenario=scenario,
                                    split="october" if later else "september", **m))
    print("Validation selection", rank(results))
    with output.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(dict.fromkeys(k for r in results for k in r)), lineterminator="\n")
        w.writeheader()
        for row in results:
            w.writerow({k: round(float(v), 6) if isinstance(v, float) else v for k, v in row.items()})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--prepare", action="store_true")
    args = parser.parse_args()
    if args.prepare:
        prepare(args.folder)
    study(args.folder, args.output)

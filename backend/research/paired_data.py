"""Public inputs for the BTC/ETH 5-minute study. No credentials or account access."""
import argparse
import datetime as dt
import hashlib
import json
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx

BASE = "https://huggingface.co/datasets/RabbitGo777/polymarket-updown-10s/resolve"
REV = "ad28cc9b8463c3846c6e111bf577a08b120558f3"
ASSETS = ("btc", "eth")
DAY = 86400
START = int(dt.datetime(2026, 11, 1, tzinfo=dt.UTC).timestamp())
END = START + 51 * DAY
EARLY = START - 61 * DAY


def batches(earlier):
    a, b = (EARLY, START) if earlier else (START, END)
    jobs = [f"{asset}-updown-5m-{ws}" for asset in ASSETS for ws in range(a, b, 300)]
    for i in range(0, len(jobs), 80):
        yield ("extra" if earlier else "gamma") + f"/{i}.json", jobs[i:i+80]


def inputs(earlier=False):
    a, b = (EARLY, START) if earlier else (START, END)
    for t in range(a, b, DAY):
        day = dt.datetime.fromtimestamp(t, dt.UTC)
        for asset in ASSETS:
            for kind in (f"polymarket.{asset}.5m", f"chainlink.{asset}"):
                name = f"{kind}_{day:%Y%m%d}.v4.10s.parquet"
                yield name, f"{BASE}/{REV}/data/{day:%Y-%m-%d}/{name}"


def verify(folder, earlier=False):
    expected = json.loads(Path(__file__).with_name("paired_hashes.json").read_text())
    for name, _ in inputs(earlier):
        with (folder / name).open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != expected[name]:
                raise ValueError(f"archive hash mismatch for {name}")
    records = {}
    for path, jobs in batches(earlier):
        batch = json.loads((folder / path).read_text())
        if not batch or not set(batch).issubset(jobs):
            raise ValueError(f"invalid market batch {path}")
        records.update(batch)
    digest = hashlib.sha256(json.dumps(records, sort_keys=True).encode()).hexdigest()
    if digest != expected["extra" if earlier else "gamma"]:
        raise ValueError("Gamma coverage or metadata changed. Compare the inputs before a new study.")
    return records


def metadata(client, jobs):
    r = client.get("https://gamma-api.polymarket.com/markets", params={
        "limit": 100, "closed": "true", "slug": jobs})
    r.raise_for_status()
    result = {}
    for m in r.json():
        prices = json.loads(m["outcomePrices"])
        if "1" not in prices:
            continue
        fee = m["feeSchedule"]
        result[m["slug"]] = [json.loads(m["outcomes"])[prices.index("1")],
                             fee["rate"] if m["feesEnabled"] else 0, fee["exponent"], m["orderMinSize"],
                             m["conditionId"], "60-second" in m["description"] and "Chainlink" in m["description"]]
    if not result:
        raise ValueError(f"empty response at {jobs[0]}")
    return json.dumps(result, sort_keys=True).encode()


def prepare(folder):
    targets = []
    for earlier in (False, True):
        (folder / ("extra" if earlier else "gamma")).mkdir(exist_ok=True, parents=True)
        targets.extend((folder / name, url) for name, url in inputs(earlier))
        targets.extend((folder / name, jobs) for name, jobs in batches(earlier))

    def fetch(job):
        path, source = job
        if path.exists():
            return
        for attempt in range(4):
            try:
                data = (metadata(client, source) if isinstance(source, list)
                        else client.get(source).raise_for_status().content)
                temp = path.with_suffix(".part")
                temp.write_bytes(data)
                temp.replace(path)
                return
            except (httpx.HTTPError, ValueError):
                if attempt == 3:
                    raise
                time.sleep(2 ** attempt)

    with httpx.Client(follow_redirects=True, timeout=90) as client, ThreadPoolExecutor(6) as pool:
        list(pool.map(fetch, targets))
    print(len(verify(folder))+len(verify(folder, True)), "market records verified")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    prepare(parser.parse_args().folder)

"""Download the pinned public sample and verify outcomes against Gamma. No wallet or database."""
import argparse
import hashlib
import json
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import duckdb
import httpx

COINS = ("btc", "eth", "sol", "xrp", "bnb", "doge")
BTC = ("polymarket-crypto-btc-5min-250ms-l2", "da05a396d41d8065dd3712ef9d6c18f1cf03e7dd")
MULTI = ("polymarket-crypto-5min-l2", "2e74c05ab8c0f5cc5379ca934c2abef857ef2a62")


def files(multi):
    dataset, revision = MULTI if multi else BTC
    for coin in COINS if multi else ["btc"]:
        name = f"{coin}.parquet"
        yield name, f"https://huggingface.co/datasets/polyorderbooks/{dataset}/resolve/{revision}/{name}"
    for coin in COINS:
        symbol = coin.upper() + "USDT"
        for date in (["2026-08-23"] if multi else [f"2026-10-{d:02d}" for d in range(2, 7)]):
            name = f"{symbol}-1s-{date}.zip"
            yield name, f"https://data.binance.vision/data/spot/daily/klines/{symbol}/1s/{name}"


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("folder", type=Path)
    ap.add_argument("--multi", action="store_true")
    args = ap.parse_args()
    args.folder.mkdir(exist_ok=True, parents=True)
    books = []
    hashes = {}
    with httpx.Client(follow_redirects=True, timeout=90) as client:
        for name, url in files(args.multi):
            dest = args.folder / name
            if not dest.exists():
                tmp = dest.with_suffix(".part")
                with client.stream("GET", url) as r, tmp.open("wb") as f:
                    r.raise_for_status()
                    for chunk in r.iter_bytes():
                        f.write(chunk)
                tmp.replace(dest)
            with dest.open("rb") as f:
                hashes[name] = hashlib.file_digest(f, "sha256").hexdigest()
            if name.endswith(".parquet"):
                books.append(str(dest))
        expected = dict(duckdb.execute("""select distinct market_slug, upper(outcome)
                    from read_parquet(?) where is_winning_outcome""", [books]).fetchall())
        slugs = sorted(expected)

        def verify(batch):
            resp = client.get("https://gamma-api.polymarket.com/markets",
                              params={"slug": batch, "limit": 100, "closed": "true"})
            resp.raise_for_status()
            out = {}
            for m in resp.json():
                prices = [float(x) for x in json.loads(m["outcomePrices"])]
                winner = json.loads(m["outcomes"])[prices.index(1.0)].upper()
                slug = m["slug"]
                if winner != expected[slug]:
                    raise ValueError(f"winner mismatch for {slug}")
                fee = m["feeSchedule"]
                out[slug] = [float(fee["rate"]) if m["feesEnabled"] else 0, float(fee["exponent"])]
            if set(out) != set(batch):
                raise ValueError(f"incomplete Gamma response for {batch[0]}")
            return out

        fees = {}
        with ThreadPoolExecutor(4) as pool:
            for batch in pool.map(verify, [slugs[i:i+40] for i in range(0, len(slugs), 40)]):
                fees.update(batch)
    print(len(fees), "verified outcomes", Counter(map(tuple, fees.values())))
    (args.folder / "metadata.json").write_text(json.dumps({"fees": fees, "sha256": hashes}, sort_keys=True))


if __name__ == "__main__":
    main()

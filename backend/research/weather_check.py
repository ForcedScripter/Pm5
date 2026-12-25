"""Offline weather forecast audit with an optional public-data preparation step."""
import argparse
import csv
import datetime as dt
import json
import math
import re
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx

# Approximate airport coordinates, forecast evaluation only.
STATIONS = {
    "london": ("EGLC", 51.505, .055, "Europe/London"),
    "paris": ("LFPB", 48.969, 2.441, "Europe/Paris"),
    "seoul": ("RKSI", 37.46, 126.441, "Asia/Seoul"),
    "nyc": ("KLGA", 40.777, -73.873, "America/New_York"),
    "dallas": ("KDAL", 32.847, -96.852, "America/Chicago"),
    "chicago": ("KORD", 41.974, -87.907, "America/Chicago"),
    "miami": ("KMIA", 25.796, -80.287, "America/New_York"),
    "tokyo": ("RJTT", 35.55, 139.78, "Asia/Tokyo"),
}
START = dt.date(2026, 11, 1)
DAYS = [START + dt.timedelta(days=i) for i in range(51)]
MONTHS = ("november", "december")


def slug(city, day):
    return f"highest-temperature-in-{city}-on-{MONTHS[day.month-11]}-{day.day}-2026"


def matches(title, celsius):
    title = title.replace("−", "-").replace("°F to ", "-")
    m = re.fullmatch(r"(-?\d+)(?:-(-?\d+))?°([CF])( or below| or higher| or above)?", title)
    if not m:
        raise ValueError(title)
    lo, hi, unit, tail = m.groups()
    value = math.floor((celsius if unit == "C" else celsius*1.8+32) + .5)
    if tail:
        return value <= int(lo) if tail == " or below" else value >= int(lo)
    return int(lo) <= value <= int(hi or lo)


def cached(client, path, url, params):
    if path.exists():
        return json.loads(path.read_text())
    path.parent.mkdir(parents=True, exist_ok=True)
    for i in range(4):
        try:
            r = client.get(url, params=params)
            r.raise_for_status()
            obj = r.json()
            tmp = path.with_suffix(".part")
            tmp.write_text(json.dumps(obj))
            tmp.replace(path)
            return obj
        except (httpx.HTTPError, ValueError):
            if i == 3:
                raise
            time.sleep(2**i)


def cases(folder):
    events = {e["slug"]: e for p in (folder/"weather").glob("*.json") for e in json.loads(p.read_text())}
    for city, (station, _, _, zone) in STATIONS.items():
        source = json.loads((folder/"forecast"/f"{city}.json").read_text())["hourly"]
        values = dict(zip(source["time"], source["temperature_2m_previous_day1"], strict=True))
        for day in DAYS:
            e = events[slug(city, day)]
            markets = sorted(e["markets"], key=lambda q: int(re.match(
                r"^-?\d+", q["groupItemTitle"].replace("−", "-")).group()))
            if not all(f"({station})" in m["description"] for m in markets):
                raise ValueError(f"station mismatch {city} {day}")
            # The final forecast hour was forecast by 23:00 the preceding day.
            # Skip the US clock change rather than conflate the repeated hour.
            if day == START and zone.startswith("America/"):
                continue
            temps = [values.get(f"{day}T{h:02}:00") for h in range(24)]
            if None in temps:
                continue
            candidates = [m for m in markets if matches(m["groupItemTitle"], max(temps))]
            if len(candidates) != 1:
                raise ValueError(e["slug"])
            m = candidates[0]
            token = json.loads(m["clobTokenIds"])[json.loads(m["outcomes"]).index("Yes")]
            at = int(dt.datetime.combine(day, dt.time(8), ZoneInfo(zone)).timestamp())
            yield city, day, m, token, at, markets


def prepare(folder):
    slugs = [slug(city, day) for city in STATIONS for day in DAYS]
    with httpx.Client(timeout=40) as client, ThreadPoolExecutor(8) as pool:
        def forecast(city):
            _, lat, lon, zone = STATIONS[city]
            cached(client, folder/"forecast"/f"{city}.json", "https://previous-runs-api.open-meteo.com/v1/forecast",
                   dict(latitude=lat, longitude=lon, timezone=zone, models="gfs_global",
                        start_date=str(START), end_date=str(DAYS[-1]), hourly="temperature_2m_previous_day1"))

        def events(i):
            cached(client, folder/"weather"/f"{i}.json", "https://gamma-api.polymarket.com/events",
                   dict(slug=slugs[i:i+20], closed="true", limit=40))

        def price(case):
            city, day, _, token, at, _ = case
            cached(client, folder/"history"/f"{city}-{day}.json", "https://data-api.polymarket.com/v2/prices-history",
                   dict(token_id=token, start=at-7200, end=at+7200, bucket_seconds=600))

        list(pool.map(forecast, STATIONS))
        list(pool.map(events, range(0, len(slugs), 20)))
        batch = list(cases(folder))
        print(len(batch), "forecast cases", flush=True)
        list(pool.map(price, batch))


def outcome(m):
    values = json.loads(m["outcomePrices"])
    yes = json.loads(m["outcomes"]).index("Yes")
    if not m["closed"] or sorted(values) != ["0", "1"]:
        raise ValueError("settlement unavailable")
    return int(values[yes])


def assess(folder):
    for city, day, m, token, at, markets in cases(folder):
        # Price history is a proxy only. Never treat a terminal point as a fill.
        history = json.loads((folder/"history"/f"{city}-{day}.json").read_text())
        points = {p["timestamp"]-at: float(p["price"]) for p in history["data"]
                  if p["resolution_seconds"] == 600}
        if len(markets) != 11 or sum(map(outcome, markets)) != 1:
            raise ValueError("expected eleven brackets and one winning bracket")
        if dt.datetime.fromisoformat(m["closedTime"]).timestamp() <= at+3000:
            raise ValueError("market closed before price check")
        if not m["feesEnabled"] or m["feeSchedule"]["exponent"] != 1:
            raise ValueError("unexpected fee schedule")
        rate = float(m["feeSchedule"]["rate"])
        won = outcome(m)
        # 08:00 local decision. Use a completed bucket. Keep all forecasts for hit rates.
        signal = points[-600]
        row = dict(city=city, date=day.isoformat(), hit=won, reference=signal,
                   plus20m=points[1200], plus40m=points[2400], fee_rate=rate,
                   center_hit=outcome(markets[5]), selected=int(.10 <= signal <= .85))
        for mode, offset, penalty in [("base", 1200, .02), ("stress", 2400, .05)]:
            price = points[offset]+penalty
            # Assume a $1 minimum, ten shares. No depth or queue data exist here.
            filled = bool(row["selected"]) and .10 <= price < 1 and 0 < points[offset] < 1
            fee = round(10*rate*price*(1-price), 5)
            row[mode] = round(10*(won-price)-fee, 5) if filled else None
        yield row


def study(folder, output):
    rows = list(assess(folder))
    with output.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=rows[0].keys(), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    for month in ("2026-11", "2026-12"):
        group = [r for r in rows if r["date"].startswith(month)]
        print(month, len(group), "forecasts", sum(r["hit"] for r in group), "hits",
              sum(r["center_hit"] for r in group), "center hits")
        for mode in ("base", "stress"):
            values = [r[mode] for r in group if r[mode] is not None]
            print(mode, len(values), "hypothetical fills", round(sum(values), 2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--prepare", action="store_true")
    args = parser.parse_args()
    if args.prepare:
        prepare(args.folder)
    study(args.folder, args.output)

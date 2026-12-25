"""Historical forecast evaluation. Reads cached public data unless --prepare is set."""
import argparse
import csv
import datetime as dt
import json
import random
from collections import defaultdict
import statistics
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx

from research import weather_check as weather

DAY = 86400
CATEGORIES = {
    "inflation": {"cpi": 10008, "ser10007": 10007},
    "labor": {"ser10028": 10028, "ser10044": 10044},
    "rates": {"fomc": 35, **{f"ser{i}": i for i in (10472, 10013, 10871, 10798, 10474, 10963)}},
}
BINARY = {"senate", "earnings"}
MODELS = ("gfs_global", "ecmwf_ifs025", "icon_global")


def sources():
    for category, pages in CATEGORIES.items():
        for name, series in pages.items():
            yield category, name, dict(series_id=series)
    yield "senate", "seats", dict(tag_slug="senate-midterm-winners")
    for i in range(20):
        yield "earnings", f"eps{i}", dict(tag_slug="earnings", offset=40*i,
                                        end_date_min="2026-01-01T00:00:00Z")


def events(folder):
    seen = set()
    for category, name, _ in sources():
        for event in json.loads((folder/f"{name}.json").read_text()):
            day, slug = event["endDate"][:10], event["slug"]
            start = "2025-01-01" if category == "inflation" else "2026-01-01"
            if not start <= day <= "2026-12-24" or "brackets" in slug or slug in seen:
                continue
            if category == "earnings" and (day < "2026-07-01" or "quarterly-earnings" not in slug):
                continue
            markets = event["markets"]
            if category == "senate":
                markets = [m for m in markets if "Democrat" in m["question"]
                           or "(D)" in m.get("groupItemTitle", "")]
            if not markets or (category in BINARY and len(markets) != 1):
                raise ValueError(slug)
            seen.add(slug)
            yield "inflation_2025" if day < "2026" else category, day, slug, markets


def midnight(day):
    return int(dt.datetime.fromisoformat(day).replace(tzinfo=dt.UTC).timestamp())


def token(m):
    return json.loads(m["clobTokenIds"])[json.loads(m["outcomes"]).index("Yes")]


def median_forecast(hourly):
    if len(hourly) != 3 or any(h["time"] != hourly[0]["time"] for h in hourly):
        raise ValueError("unmatched forecast hours")
    key = "temperature_2m_previous_day1"
    triples = zip(*(h[key] for h in hourly), strict=True)
    values = [statistics.median(v) if None not in v else None for v in triples]
    return {"hourly": {"time": hourly[0]["time"], key: values}}


def prepare(folder):
    wx = folder/"wx"
    with httpx.Client(timeout=60) as client, ThreadPoolExecutor(8) as pool:
        def page(source):
            _, name, params = source
            weather.cached(client, folder/f"{name}.json", "https://gamma-api.polymarket.com/events",
                           dict(limit=40, closed="true", order="endDate", ascending="false", **params))

        def price(job):
            tok, end = job
            weather.cached(client, folder/"prices"/f"{tok}.json",
                           "https://data-api.polymarket.com/v2/prices-history",
                           dict(token_id=tok, start=end-12*DAY, end=end-2*DAY, bucket_seconds=DAY))

        def forecast(city):
            _, lat, lon, zone = weather.STATIONS[city]
            models = [weather.cached(
                client, wx/model/f"{city}.json", "https://previous-runs-api.open-meteo.com/v1/forecast",
                dict(latitude=lat, longitude=lon, timezone=zone, models=model,
                     start_date=str(weather.START), end_date=str(weather.DAYS[-1]),
                     hourly="temperature_2m_previous_day1"))["hourly"] for model in MODELS]
            path = wx/"forecast"/f"{city}.json"
            combined = median_forecast(models)
            if path.exists() and json.loads(path.read_text()) != combined:
                raise ValueError("changed forecast, use a fresh cache for matching token histories")
            path.write_text(json.dumps(combined))

        list(pool.map(page, sources()))
        jobs = {(token(m), midnight(d)) for _, d, _, ms in events(folder) for m in ms}
        list(pool.map(price, sorted(jobs)))
        (wx/"forecast").mkdir(parents=True, exist_ok=True)
        list(pool.map(forecast, weather.STATIONS))
    weather.prepare(wx)


def marks(points, end):
    # A zero-resolution settlement can share or precede a daily timestamp.
    result = {}
    for point in points:
        t, p = point["timestamp"], float(point["price"])
        if point["resolution_seconds"] == DAY and 0 < p < 1 and t in (end-6*DAY, end-5*DAY, end-4*DAY):
            if t in result:
                raise ValueError("duplicate daily mark")
            result[t] = p
    return [result.get(end-n*DAY) for n in (6, 5, 4)]


def net(hit, mark, penalty, rate):
    if mark is None or not 0 < mark < 1:
        return None
    price = round(mark + penalty, 8)
    if not .10 <= price < 1:
        return None
    fee = round(10 * rate * price * (1-price), 5)
    return round(10*(hit-price)-fee, 5)


def score(folder, category, day, markets):
    end = midnight(day)
    if any(dt.datetime.fromisoformat(m["startDate"]).timestamp() >= end-5*DAY for m in markets):
        return dict(status="listed_late")
    if any(dt.datetime.fromisoformat(m["closedTime"]).timestamp() <= end-3*DAY for m in markets):
        return dict(status="closed_early")
    histories = [marks(json.loads((folder/"prices"/f"{token(m)}.json").read_text())["data"], end)
                 for m in markets]
    if any(h[0] is None for h in histories):
        return dict(status="missing_reference")
    # Selection depends only on the earlier bucket. Break ties by numeric market ID.
    i = max(range(len(markets)), key=lambda j: (histories[j][0], -int(markets[j]["id"])))
    m = markets[i]
    reverse = category in BINARY and histories[i][0] < .5
    ref, base, stress = [round(1-p, 8) if reverse and p is not None else p for p in histories[i]]
    labels = list(map(weather.outcome, markets))
    if category not in BINARY and sum(labels) != 1:
        raise ValueError("expected a single winner")
    hit = 1-labels[i] if reverse else labels[i]
    if m["orderMinSize"] > 10 or (m["feesEnabled"] and m["feeSchedule"]["exponent"] != 1):
        raise ValueError("unexpected trading terms")
    rate = float(m["feeSchedule"]["rate"]) if m["feesEnabled"] else 0
    row = dict(status="scored", market=m["id"], side="No" if reverse else "Yes", hit=hit,
               reference=ref, next_day=base, second_day=stress, fee_rate=rate)
    if category == "rates":
        hold, = [labels[j] for j, a in enumerate(markets) if a["groupItemTitle"].lower() == "no change"]
        row["unchanged"] = hold
    if .10 <= ref <= .95:
        row["base"] = net(hit, base, .02, rate)
        row["stress"] = net(hit, stress, .05, max(rate, .05 if category in BINARY else .01))
    return row


def assess(folder):
    seen = set()
    for cat, day, slug, ms in sorted(events(folder), key=lambda e: (e[1], e[3][0]["startDate"], e[2])):
        split = "2026-10-01" if cat == "earnings" else f"{day[:4]}-07-01"
        period = "cycle" if cat == "senate" else "early" if day < split else "late"
        row = dict(category=cat, period=period, date=day, slug=slug)
        key = (day, slug.split("-quarterly-earnings")[0])
        if cat == "earnings" and key in seen:
            row.update(status="duplicate")
        else:
            seen.add(key)
            row.update(score(folder, cat, day, ms))
        yield row


def export(rows, output):
    with output.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(dict.fromkeys(k for r in rows for k in r)), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def summarize(rows):
    for cat in sorted({r["category"] for r in rows}):
        sample = [r for r in rows if r["category"] == cat]
        periods = sorted({r["period"] for r in sample})
        for period in (periods if len(periods) > 1 else []) + ["all"]:
            group = [r for r in sample if period == "all" or r["period"] == period]
            scored = [r for r in group if r.get("hit") not in ("", None)]
            if not scored:
                continue
            summary = dict(category=cat, period=period, candidates=len(group), scored=len(scored),
                           hits=sum(int(r["hit"]) for r in scored))
            for mode in ("base", "stress"):
                pnl = [float(r[mode]) for r in scored if r.get(mode) not in ("", None)]
                summary[mode+"_count"] = len(pnl)
                summary[mode+"_net"] = round(sum(pnl), 2) if pnl else None
            paired = [r for r in scored if all(r.get(k) not in ("", None) for k in ("base", "stress"))]
            summary["paired"] = len(paired)
            for mode in ("base", "stress"):
                summary["paired_"+mode] = round(sum(float(r[mode]) for r in paired), 2) if paired else None
            yield summary


def diagnostics(rows):
    for category in ("senate", "earnings"):
        group = [r for r in rows if r["category"] == category and r["hit"] != ""]
        if group:
            brier = statistics.mean((float(r["reference"])-int(r["hit"]))**2 for r in group)
            print(category, "Brier", round(brier, 4))
    # Preserve dependence between annual and monthly questions in the same release month.
    for category in ("inflation_2025", "inflation", "both"):
        for mode in ("base", "stress"):
            months = defaultdict(float)
            for r in rows:
                if r["category"].startswith("inflation") and category in ("both", r["category"]) and r[mode]:
                    months[r["date"][:7]] += float(r[mode])
            values = sorted(months.values())
            n = len(values)
            if n < 4:
                continue
            rng = random.Random(25)
            totals = sorted(sum(rng.choices(values, k=n)) for _ in range(20000))
            print(category, mode, n, "months, total", round(sum(values), 2),
                  "without top three", round(sum(values[:-3]), 2),
                  "95% resampled totals", round(totals[499], 2), round(totals[19499], 2))


def run(folder, dest, replay):
    files = [dest/"market-panel.csv", dest/"weather-ensemble.csv"]
    if not replay:
        dest.mkdir(exist_ok=True, parents=True)
        export(list(assess(folder)), files[0])
        export(list(weather.assess(folder/"wx")), files[1])
    with files[0].open() as f, files[1].open() as g:
        rows = list(csv.DictReader(f))
        for r in csv.DictReader(g):
            r.update(category="weather", period="early" if r["date"] < "2026-12-01" else "late")
            rows.append(r)
    summary = list(summarize(rows))
    export(summary, dest/"market-summary.csv")
    print((dest/"market-summary.csv").read_text())
    diagnostics(rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, help="dedicated cache directory")
    parser.add_argument("dest", type=Path, help="directory for study CSVs")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--prepare", action="store_true", help="fetch public archives")
    mode.add_argument("--replay", action="store_true", help="summarize the saved CSVs only")
    args = parser.parse_args()
    if args.prepare:
        prepare(args.folder)
    run(args.folder, args.dest, args.replay)

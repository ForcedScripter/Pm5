import csv
import json
from pathlib import Path

import pytest

from research.market_panel import DAY, marks, median_forecast, midnight, net, score, summarize


def test_daily_window_ignores_resolution_and_incomplete_history():
    points = [dict(timestamp=-i*DAY, price=p, resolution_seconds=size) for i, p, size in (
        (6, .52, DAY), (6, 1, 0), (5, .7, 600), (4, 0, DAY), (3, .8, DAY))]
    assert marks(points, 0) == [.52, None, None]
    with pytest.raises(ValueError):
        marks(points + points, 0)


def test_reverse_uses_only_reference_and_never_backfills_price(tmp_path):
    day = "2026-12-20"
    market = dict(clobTokenIds='["1","2"]', outcomes='["No","Yes"]', closed=True,
                  outcomePrices='["1","0"]', startDate="2026-11-20T00:00Z", id="123",
                  closedTime="2026-12-20T12:00Z", feesEnabled=False, orderMinSize=5)
    points = [dict(timestamp=midnight(day)-i*DAY, price=p, resolution_seconds=DAY)
              for i, p in [(6, .25), (4, .8)]]
    (tmp_path/"prices").mkdir()
    (tmp_path/"prices"/"2.json").write_text(json.dumps({"data": points}))
    row = score(tmp_path, "senate", day, [market])
    assert (row["side"], row["hit"], row["reference"]) == ("No", 1, .75)
    assert row["base"] is None and row["stress"] == 7.40625
    market["closedTime"] = "2026-12-16T00:00Z"
    assert score(tmp_path, "senate", day, [market])["status"] == "closed_early"


def test_hourly_median_precedes_daily_max():
    key = "temperature_2m_previous_day1"
    group = [{"time": ["a", "b", "c"], key: v} for v in ([9, 0, 4], [0, 8, 1], [2, 3, None])]
    assert median_forecast(group)["hourly"][key] == [2, 3, None]
    group[-1]["time"].reverse()
    with pytest.raises(ValueError):
        median_forecast(group)


def test_minimum_and_ceiling():
    assert net(0, .08, .02, .01) == -1.009
    assert net(1, .079, .02, .01) is None
    assert net(1, .95, .05, .05) is None


def test_common_sample_keeps_zero_net_and_excludes_missing():
    rows = [dict(category="x", period="early", hit=0, base=b, stress=s)
            for b, s in [(0, -1), (-2, ""), ("", -4)]]
    result, = summarize(rows)
    assert result["paired"] == 1 and result["paired_base"] == 0 and result["paired_stress"] == -1


@pytest.mark.parametrize("name", ["market-panel", "weather-ensemble"])
def test_exported_net_from_marks(name):
    path = Path(__file__).resolve().parents[2]/"docs"/f"{name}.csv"
    if not path.exists():
        pytest.skip("backend-only checkout")
    with path.open() as f:
        for r in csv.DictReader(f):
            if not r["hit"]:
                assert not r["base"] and not r["stress"]
                continue
            wx = name == "weather-ensemble"
            eligible = .10 <= float(r["reference"]) <= (.85 if wx else .95)
            for mode, key, cost in [("base", "plus20m" if wx else "next_day", .02),
                                    ("stress", "plus40m" if wx else "second_day", .05)]:
                mark = float(r[key] or 0)
                price = round(mark + cost, 8)
                if not eligible or not 0 < mark < 1 or not .1 <= price < 1:
                    assert r[mode] == ""
                    continue
                rate = float(r["fee_rate"])
                if not wx and mode == "stress":
                    rate = max(rate, .05 if r["category"] in ("senate", "earnings") else .01)
                expected = 10*int(r["hit"]) - 10*price - 10*price*(1-price)*rate
                assert float(r[mode]) == pytest.approx(expected, abs=.0000051)

# Weather, SOL and XRP paper study · December 25, 2026

**No stable profit identified.** The winning November crypto rule lost in December. An XRP result picked after seeing the December results reversed under worse execution across four periods. The weather forecasts beat a simple accuracy benchmark, but the modeled cost of buying the predicted ranges exceeded their payouts.

[Weather observations](weather-check.csv) · [15-minute results](quarter-hour.csv) · [Original five-minute study](independent-study.md)

## Weather

We checked 408 resolved city-days in London, Paris, Seoul, New York City, Dallas, Chicago, Miami and Tokyo. Each event had 11 ranges and one winning range. Excluding the four US cities on the November 1 clock change left 404 forecasts. For each city we checked the airport identifier in the market rules and used approximate airport coordinates for the forecast. A forecast grid cell can differ from the official station.

| Local period | Forecast hit | Middle range hit | Base estimate | Stress estimate |
|---|---:|---:|---:|---:|
| November | 66 / 236 | 60 / 236 | −$155.36 | −$205.30 |
| December 1–21 | 55 / 168 | 46 / 168 | −$47.70 | −$84.63 |
| Combined | 121 / 404 | 106 / 404 | −$203.07 | −$289.93 |

These are **price sensitivity estimates**. The public historical price series does not include the contemporaneous ask or available size. It cannot establish that a trade would have filled. The middle range is a simple benchmark, independent of prices. The difference in hits alone cannot establish an advantage over prices. The two periods use the same rule with no fitting.

- Take the maximum of 24 local hourly GFS temperature forecasts, each made 24 hours before the hour it predicts. These forecasts come from different model runs. Convert to the unit in the contract, round halves upward, and score the corresponding range against the resolved outcome. Use the airport specified by the event. The latest forecast hour corresponds to a prediction made at 23:00 on the previous day. The study allows until 08:00 local time for publication. Exact arrival times were unavailable.
- Use the 07:50 ten-minute price bucket as the reference. Select predictions priced from $0.10 to $0.85. Base assumes ten shares at the 08:20 bucket price plus two cents each. Stress uses the 08:40 bucket plus five cents. Exclude prices below $0.10 or at least $1 after the adjustment and any terminal points. Charge each market's taker fee. Hold until the outcome is known. There were 267 base and 268 stressed hypothetical purchases. A price adjustment can cross the minimum notional threshold. Empty P&L cells indicate no purchase.
- Forecast accuracy covers every scored city-day, including unpurchased predictions. The CSV records the reference and delayed price proxies. It omits airport observations and any personal information.

## Fifteen-minute SOL and XRP markets

We compared 24 variations of the six [original rules](independent-study.md) across two assets at 9 and 12 minutes. We matched 4,879 SOL and 4,877 XRP markets by condition and outcome in November and December, before filtering for valid quotes. The first 15 days of November were reserved for model fitting, with five minutes after market close excluded from training until settlement. November 16–30 was the selection period. December 1–21 was the test. The Chainlink archive ends at 16:56 UTC on December 21. Missing inputs led to skipped decisions.

The selection rule requires 100 fills under each assumption, then compares the smaller of normal and stressed net results. **SOL trend at minute nine** won selection with +$9.99 normal and +$26.00 stressed. In December, 246 of 329 normal fills won, or 74.8%. Break-even required 79.6%. The loss was $158.02 with a $217.64 peak-to-trough drawdown. The stress result was −$126.19. Only seven of the 24 normal runs finished December positive.

### A promising result that changed under stress

The XRP fair-value rule stood out after the December comparison. It uses the distance between a lagged Chainlink price and an opening average, scaled by recent volatility and time remaining. It approximates the odds of settlement above the reference. This approximation can be wrong, especially when volatility changes.

| XRP fair value, minute nine | Normal fills | Normal net | Stressed net |
|---|---:|---:|---:|
| September | 179 | −$155.05 | −$120.63 |
| October | 385 | +$139.27 | +$44.87 |
| November 16–30 | 157 | +$0.32 | +$2.15 |
| December 1–21 | 252 | +$82.89 | +$56.88 |
| Total | 973 | +$67.43 | −$16.72 |

September and October were checked afterward on 4,842 additional XRP markets with the rule unchanged. They test sensitivity to earlier dates. The XRP finding was selected after looking at December, so it needs an untouched forward test. In December alone, $77.36 of the $82.89 came from one week. Resampling whole days gave a descriptive 95% range of −$53.38 to +$224.53. A fixed-size experiment can suffer large losses and does not establish a sustainable return on a bankroll.

Normal fills require a matching two-sided book and sufficient visible size ten seconds later. Stress uses 20 seconds and a one-cent worse price. Both reject a price increase above two cents, including slippage. Both use ten shares per fill and a 0.01 taker fee coefficient, matching the sampled markets. The totals assume sufficient capital and exclude compounding. The study does not simulate queue priority or intrabar price changes. The scenarios can fill different orders. The CSV reports dollar amounts, rate fractions and weeks relative to the start of each segment. Bootstrap ranges are descriptive and do not adjust for selection or serial dependence. The no-position comparison is $0 with no drawdown.

## Reproduce

Use Python 3.12 in the backend directory. Preparation calls public data providers. Subsequent runs can omit the preparation flag to use the cache. The crypto runner verifies input hashes. Weather is a dated export and upstream revisions can change a fresh download. No credentials, database or trading interface are needed.

```bash
python -m pip install -r requirements.txt duckdb==2.0.1 pytest
python -m research.weather_check data/weather data/weather/results.csv --prepare
python -m research.quarter_hour data/quarter data/quarter/results.csv --prepare
python -m pytest -q research/
```

The dashboard's separate five-minute history loader also moved to Data API v2. It only keeps completed, nonterminal minute buckets. The offline crypto study uses external books and does not depend on that loader.

## Sources and attribution

- [keydata.shop, Polymarket Crypto Up/Down 5m and 15m with Binance and Chainlink](https://huggingface.co/datasets/RabbitGo777/polymarket-updown-10s/tree/0d41a5474d1c4113888d567ddf02ec47ffc426a7), CC BY 4.0. We filtered, paired and aggregated ten-second books and oracle observations.
- [Open-Meteo Previous Runs API](https://open-meteo.com/en/docs/previous-runs-api), GFS global hourly forecasts from NOAA, processed into daily maxima and market ranges. [Open-Meteo attribution and terms](https://open-meteo.com/en/terms).
- Polymarket [Gamma events](https://gamma-api.polymarket.com/events), [Gamma markets](https://gamma-api.polymarket.com/markets), [Data API v2](https://docs.polymarket.com/migrate/data-api-v1-to-v2), [fees](https://docs.polymarket.com/trading/fees) and example [temperature](https://polymarket.com/event/highest-temperature-in-london-on-december-12-2026) and [XRP](https://polymarket.com/event/xrp-updown-15m-1798176600) terms.

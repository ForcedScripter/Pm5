# Testing five Polymarket categories · 25 December 2026

**None of the tested rules showed stable profit.** US inflation was positive in both halves of 2026 but negative in both halves of 2025. The 2026 earnings gain disappeared with worse execution. A correct central-bank forecast was common, yet the eligible forecasts cost more than they paid out.

[Period totals and paired comparisons](market-summary.csv) · [Non-weather event rows](market-panel.csv) · [Weather rows](weather-ensemble.csv) · [Python study](../backend/research/market_panel.py)

## Results

The study scored 1,158 forecasts. The economic indicators category is split into inflation and labor. The financial test uses quarterly corporate earnings contracts several days before their scheduled end. Dollar figures are simulated net totals for ten shares per eligible observation, held to resolution. Different sample sizes and prices make these totals unsuitable for ranking returns on capital.

| Sample | Correct / scored | Base purchases | Base net | Stress purchases | Stress net |
|---|---:|---:|---:|---:|---:|
| US CPI, 2026 | 15 / 22 | 20 | +$29.59 | 20 | +$25.77 |
| US CPI, 2025 cross-check | 11 / 21 | 21 | −$7.75 | 21 | −$15.21 |
| US payrolls and unemployment, 2026 | 4 / 22 | 22 | −$36.09 | 22 | −$42.27 |
| Seven central banks, 2026 | 40 / 44 | 19 | −$12.93 | 18 | −$20.21 |
| US Senate, 2026 | 31 / 35 | 13 | −$10.80 | 13 | −$16.08 |
| Weather ensemble, Nov 1–Dec 21, 2026 | 115 / 404 | 275 | −$107.27 | 277 | −$188.56 |
| Earnings, Jul–Dec 2026 | 476 / 610 | 592 | +$89.18 | 570 | −$74.80 |

**These are estimates from price histories.** The archive used here lacks executable asks, available quantity and queue position. The costs are sensitivity assumptions. There is no evidence that every simulated purchase could have filled. The estimates assume sufficient funds for all overlapping positions and omit capital lockup, taxes and transfer costs. No orders or account access were involved.

## Checks that changed the interpretation

- **Inflation.** The 2026 base result came from 11 months with eligible observations. Removing the three strongest months, June, September and December, leaves −$2.36. The same test under stress leaves −$3.28. The 2025 sample was added after seeing the 2026 result. Even excluding October–December 2025 because of [disrupted CPI publication](https://www.bls.gov/cpi/additional-resources/2025-federal-government-shutdown-impact-cpi-faq.htm), January–September lost $2.85 base and $8.08 stressed. We scored contract settlements, including any fallback provisions.
- **Uncertainty.** The two years together yielded +$21.84 base and +$10.56 stressed. Resampling the 23 observed calendar months with replacement 20,000 times kept monthly and annual questions together. The middle 95% of simulated totals ranged from −$32.45 to +$75.63 base and −$42.71 to +$63.39 stressed. This descriptive check assumes exchangeable months and cannot correct for selecting CPI after comparing markets or for serial dependence.
- **Earnings.** The base gain fell from $82.28 in July–September to $6.89 in October–December. On the same 570 observations eligible in both scenarios, base earned $96.52 and stress lost $74.80. Even keeping the historical fee rates in the delayed scenario yielded −$39.74. Forecasting Yes on every scored question would have got 439 of 610 right, versus 476 for the market favorite.
- **Central banks.** The favorite beat an unchanged-rate forecast by 40 correct to 27 on the same 44 meetings. Only 19 qualified in the base scenario. Those 19 included four losses. The other 25 forecasts cannot be counted as profitable purchases.
- **Senate calibration.** The favored side averaged 89.6% implied probability and won 88.6% of races. Its mean squared probability error (Brier score) was 0.0714, versus 0.25 for a constant 50% forecast. The 25 favorites at or above 90% all won, while just six of ten below 90% won. The 13 base purchases had nine wins. Shared election conditions limit what one cycle can establish.
- **Weather.** The median of three forecasts beat the middle temperature range (106 hits) but trailed [GFS alone](other-markets.md) (121). The ensemble lost $118.18 in November. December's +$10.91 became −$25.26 under stress. Two additional observations qualified under stress. Restricting December to the same 97 purchases still produced −$22.64.

## Data and timing

[Polymarket Gamma events](https://docs.polymarket.com/api-reference/events/list-events) supplied the resolved outcomes and market terms. The sample uses closed events through December 24, 2026. The 811 non-weather candidates include 46 CPI questions, 23 labor questions, 50 decisions (US, euro area, UK, Japan, Russia, India and South Africa), 35 Senate races and 657 earnings questions. We retained the first listing per ticker and scheduled end date, removing 13 repeats. A further 29 were listed too late, six closed early and nine lacked a complete reference. Event rows preserve exclusions. This sample depends on available closed listings, metadata and archive coverage.

- D is midnight UTC on the recorded event end date. It can differ from the actual announcement date. At D minus five days, use the daily price bucket stamped D minus six. Require all candidate brackets to have valid prices and a single eventual winner. Choose the highest Yes price, breaking ties by lower market ID. For earnings and the Democratic Senate contract in each race, choose the more probable side with Yes winning ties. Estimate No as one minus Yes. This tests the crowd forecast. No independent economic, polling or earnings model was fitted.
- Use only regular daily points from [Data API v2](https://docs.polymarket.com/migrate/data-api-v1-to-v2). Ignore zero-resolution settlement entries, including those backdated in the feed. Require listing before the decision and closure after the end of the second pricing bucket. Scheduled dates, final contract sets and close times are retrospective metadata. There is no point-in-time record of listing revisions or tradability.
- For non-weather estimates, use references from $0.10 through $0.95. Base uses the following daily bucket (D minus five) plus $0.02 per share. Stress uses D minus four plus $0.05. Skip missing marks and adjusted prices below $0.10 or at least $1. Apply the [taker fee formula](https://docs.polymarket.com/trading/fees) of ten times the rate times price times one minus price, rounded to five decimals. Use archived market rates, with a hypothetical stress floor of 5% for Senate and earnings and 1% for macro. These floors are scenario choices. Blank net cells are skipped observations.
- For weather, use the same [eight airport locations and ten-minute price windows](other-markets.md) as the earlier study. Take the hourly median of GFS Global, ECMWF IFS 0.25° and ICON Global [Open-Meteo previous-day forecasts](https://open-meteo.com/en/docs/previous-runs-api), then the maximum over 24 local hours. This combines forecasts from different runs. Exact publication times were unavailable. Four US clock-change cases were excluded from 408 city-days. Reference prices at 07:50 local time must be $0.10–$0.85. Use 08:20 plus $0.02 or 08:40 plus $0.05, with archived fees in both cases.
- Early and late are calendar halves for macro, Q3 versus Q4 for earnings, and November versus December for weather. These are descriptive splits. The Senate has only one cycle. Totals use unrounded sums before display.

## Reproduce

From the backend directory with Python 3.12 and httpx installed, the first command recalculates the summary and diagnostics from the committed CSVs. The second fetches public data into a dedicated cache and rebuilds all outputs separately. Later API revisions and pagination can change the fetched sample. Omit the preparation flag to rerun from a populated cache.

```bash
python -m research.market_panel /tmp/pm5-panel ../docs --replay
python -m research.market_panel /tmp/pm5-panel /tmp/pm5-results --prepare
python -m pytest -q research/
```

The study is isolated from execution. A more conclusive test would need new, timestamped forecasts and contemporaneous two-sided order books with available sizes, with the evaluation rule fixed before new outcomes arrive.

# Pm5 · BTC and ETH five-minute markets

**Decision on 23 December 2026 — keep the candidates offline.** The November selection lost in December. The best December result became a loss when execution slowed. The ETH trend rule looked stronger across the two execution scenarios but lost in both earlier months. Sitting out produced $0 with no drawdown.

[All 162 scenario results](independent-results.csv) · [Offline research code](../backend/research/paired_study.py) · [Input hashes](../backend/research/paired_hashes.json)

## What happened

Each figure below is net simulated P&L in dollars for ten shares per fill held to settlement. Rows represent separate experiments. The four-period sum applies the December fee schedule throughout for comparison. It assumes sufficient capital for every eligible fill. It is neither a return on a $200 bankroll nor an estimate of future income.

| Candidate | Sep | Oct | Nov 16–30 | Dec 1–21 | Sum | Sum under stress |
|---|---:|---:|---:|---:|---:|---:|
| BTC contrarian, 240 s | −177.41 | −29.53 | +185.06 | −47.06 | −68.94 | −143.65 |
| ETH favorite, 180 s | −219.01 | −296.15 | +50.89 | +112.97 | −351.30 | −951.57 |
| ETH trend, 180 s | −190.87 | −67.34 | +106.18 | +71.50 | −80.52 | −280.47 |
| No position | 0 | 0 | 0 | 0 | 0 | 0 |

October BTC excludes October 3–6, which the previous audit used. Column sums use unrounded numbers. The CSV also shows contemporaneous market fees in the archive scenario.

### Why the high win rate lost money

Across the four periods, ETH trend generated 5,650 signals and 2,645 modeled fills. It won 1,937 times, or **73.23%**. At ten shares each, winning positions paid $19,370. Entry costs including $45.08 of fees totaled $19,450.52. At those prices it needed **73.54%** wins to break even. A high hit rate alone can hide a negative result.

In December alone ETH trend earned $71.50, with a $111.98 closed-trade drawdown. The three weeks returned +$49.41, −$77.52 and +$99.61. With slower fills and worse prices, net fell to +$39.70 and removing the best day left −$22.75. A descriptive 95% day-bootstrap range for the normal December total ran from −$139.75 to +$289.77. This is wide enough to include a material loss.

### Choosing a winner before seeing December

Six rules, two assets and two decision times gave 24 candidates. Fit the statistical model on November 1–15, leaving five minutes after market close for settlement. Compare candidates November 16–30. Require at least 100 fills in both normal and stressed execution. Rank by the lower of those two net results. The top candidate, BTC contrarian at 240 seconds, earned $185.06 normally and $84.12 under stress in validation. Its December results were −$47.06 and −$60.38.

Only 3 of 24 candidates finished December positive at normal execution. The highest, ETH favorite at 180 seconds, fell from +$112.97 to −$50.59 under stress. ETH trend remained positive in both scenarios. The other positive normal result, ETH logistic regression at 180 seconds, had only six fills. Those observations were made after seeing December. They are exploratory. September and October were then checked with the same rules for the three candidates shown above. This backward check tests sensitivity to the period. It does not provide another forward test.

## Mechanics and limitations

- The archive spans September 1 through December 21 UTC. There were 64,459 resolved Gamma records across 64,512 possible asset windows. We matched the condition ID and both winner labels to Gamma in 62,131 distinct markets with at least one paired observation before liquidity checks. Seventy-eight paired observations had inconsistent or missing winner labels. We excluded those observations. The study uses 448 checksummed daily files.
- Prices are from ten-second bars. Signals use a completed bar at second 180 or 240. Fills use the exact bar ten seconds later. Stress uses twenty seconds and one additional cent of adverse price movement. Both scenarios reject prices more than two cents above the signal ask, missing quotes or inadequate top size. A missed observation stays unfilled. Different scenarios can fill different orders.
- Require valid two-sided books on both outcomes, recent quotes and depth within two seconds, matching best and first ladder prices, and the smaller displayed size. Exclude crossed books. Signal spreads cannot exceed two cents. Signal asks must be between $0.12 and $0.90. Require at least $1 of filled notional. The short delay and visible size still cannot establish actual fills, queue order, or liquidity between samples. Missing and stale books can bias which signals survive.
- A separate check found **zero** cases among 235,296 valid paired snapshots where ten shares of both outcomes were visibly available for less than $10 combined after December fees. This covers only six sampled timestamps per market. The two legs would also face separate fill risk.
- Use the recorded winner for payout only. All rules share the same data availability screen. Use the prior Chainlink bar as an opening TWAP proxy and a price bar timestamped 20 seconds before the decision, with a lag below ten seconds. Reject insufficient trailing history. A sampled TWAP can differ from the exact resolution reference.
- Favorite and contrarian use the market midpoint. Depth uses bid size imbalance in shares. Trend uses the direction of the volatility-scaled Chainlink move from the opening reference. Fair applies a diffusion approximation to the remaining TWAP. Residual fits logistic regression on market log-odds, the scaled move and bid imbalance. All parameters are in the script. The last two models require a three-cent modeled advantage after fees. No language model supplies prices or decisions.
- Normal and stress use taker fee coefficients of 0.05 for BTC and 0.01 for ETH. Archive uses each market's historical coefficient. Fees are rounded to five decimals. No rebates, maker fills or external cash movement costs are assumed. Exposure and drawdown are measured over independent fixed-size fills without portfolio funding constraints or compounding. Results cannot be added across strategies as if all could trade the same capital.
- Daily statistics group trades by UTC market start. Zero-trade days count as zero. Weeks start at the beginning of each segment, and the last can be partial. Bootstrap percentiles use 10,000 same-length resamples of days with replacement. Serial dependence and choosing among many candidates reduce the strength of this evidence. No claim of statistical significance is made.

## Reproduce

Use Python 3.12 from the backend directory. Preparation downloads about 795 MB of archives plus public Gamma metadata. The two study commands do not need a wallet, API key, database or running bot. If market metadata changes, verification stops instead of silently changing the sample.

```bash
python -m pip install -r requirements.txt duckdb==2.0.1 pytest
python -m research.paired_data data/paired
python -m research.paired_study data/paired data/paired/results.csv
python -m pytest -q research/test_paired_study.py
```

## Sources

- [keydata.shop, Polymarket Crypto Up/Down 5m and 15m with Binance and Chainlink, ten-second bars](https://huggingface.co/datasets/RabbitGo777/polymarket-updown-10s/tree/ad28cc9b8463c3846c6e111bf577a08b120558f3), CC BY 4.0. We filtered, matched, transformed and aggregated the BTC and ETH books and Chainlink observations.
- [Polymarket Gamma markets](https://gamma-api.polymarket.com/markets), [fees](https://docs.polymarket.com/trading/fees), [order execution](https://docs.polymarket.com/trading/place-orders), and representative [BTC](https://polymarket.com/event/btc-updown-5m-1797940200) and [ETH](https://polymarket.com/event/eth-updown-5m-1797911700) market terms.
- Methodological background on [prediction versus execution](https://arxiv.org/abs/2612.15568) and [executable arbitrage](https://arxiv.org/abs/2608.00666). All reported P&L comes from this study.

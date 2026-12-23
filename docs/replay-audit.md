# Pm5 replay audit · 23 December 2026

**Keep the bot in paper mode.** The dashboard preset lost $13.64 on a $200 BTC replay using the December fee schedule. Its last 28 trades lost $6.84. Combining every eligible BTC strategy lost $47.97 and hit the drawdown limit before the holdout. A few isolated runs earned money, but the results varied sharply with the period and execution assumptions.

[100 replay runs](replay-results.csv) · [16 AI session runs](ai-sessions.csv) · [Input checksums](../backend/research/sources.json)

## What changed the conclusion

Pocket Aces showed +$6.61 across 47 trades on the original main branch. With the same historical fee schedule, corrected timing and execution produced −$13.44 across 64 trades. This comparison changes several assumptions together. It cannot isolate the effect of one bug.

The original AI replay let training-period predictions affect the bankroll and limits. It earned $38.83 overall but lost $1.44 in its holdout. The revised replay trains on earlier settled rounds and trades only after the split. Its $12.72 gain under December fees came with a $39.74 peak-to-trough loss and reversed in most rolling tests.

## BTC results

Each row starts with $200 and the repository's default risk limits. The table uses December 23 fees on October books. Dollar figures include simulated taker fees. Drawdown uses closed trades. Stress results include an extra cent against each fill and slower execution. Changes in fill eligibility can improve a stressed result by skipping losing trades.

| Strategy | Trades | Net | Drawdown | Holdout trades | Holdout net | Stress net |
|---|---:|---:|---:|---:|---:|---:|
| Dashboard selection | 79 | −13.64 | 24.82 | 28 | −6.84 | −0.15 |
| All eligible together | 79 | −47.97 | 50.73 | 0 | — | −48.59 |
| AI Strat | 58 | +12.72 | 39.74 | 58 | +12.72 | +3.61 |
| Constellation | 25 | +6.32 | 9.52 | 3 | +10.51 | +17.93 |
| Custom BTC | 12 | +1.30 | 19.26 | 2 | −3.48 | +2.00 |
| Mean Reversion | 9 | +14.31 | 7.99 | 2 | +5.04 | −14.06 |
| Pocket Aces | 64 | −15.46 | 24.75 | 29 | −4.27 | +1.65 |
| Odds Scalper | 113 | −40.47 | 45.47 | 29 | +4.99 | −51.40 |
| Later momentum entry | 27 | −20.25 | 25.96 | 7 | −7.26 | −13.26 |
| Pocket Aces, single entry | 67 | −5.13 | 22.00 | 29 | −1.79 | +8.45 |
| Stronger bounce confirmation | 105 | −24.67 | 27.16 | 28 | −3.62 | −50.28 |

The dashboard combines Constellation, Custom BTC and Pocket Aces. All eligible adds the AI model, Mean Reversion and Odds Scalper. The shared runs use the database sampling cadence for every strategy. Standalone scalps use the finer source data.

**Constellation is worth tracking on paper.** Only three BTC holdout trades and one six-coin holdout trade qualified. The BTC gain disappeared when the best UTC day was removed. A five-second-only preliminary run also changed the sign of its result under the legacy 0.07 assumption. Sampling matters.

**Scalping had little room for costs.** At the archived fee rate the original scalp rule lost $15.95. Applying December rates changed both exits and fees, producing a $40.47 loss including $39.20 in fees. The earlier $51.62 loss used the legacy 0.07 rate. Requiring a 2¢ reversal, two seconds of confirmation and a one-cent spread reduced losses but failed to produce a positive net result.

**The six-coin sample lasted only 44 windows.** The dashboard gained $12.27, with four holdout trades. Custom ETH had one fill and no holdout fills. The sample was too short to train AI before the split. The October dataset has BTC outcome books only. Other coins supply Binance features there.

## Does the AI result repeat?

After the single holdout, we tested four successive sessions of up to 12 hours. Each model used the previous 24 hours, excluding outcomes still awaiting modeled settlement. Each session started with a fresh $200 and fresh risk limits. These sessions overlap the earlier experiment's dates. They check sensitivity and cannot serve as independent confirmation.

| Model settings | Session 1 | Session 2 | Session 3 | Session 4 | Sum of session P&L |
|---|---:|---:|---:|---:|---:|
| Default | −47.91 | −13.76 | +18.00 | −15.72 | −59.40 |
| Selective | −31.23 | −22.33 | +46.58 | −14.88 | −21.85 |

Selective requires 65% model probability, at least six percentage points above fee-adjusted break-even and at most a 1¢ spread. Both settings lost in three sessions. Under stress the sums were −$85.55 and −$45.34. These are independent account resets, so summing them does not describe a continuous portfolio.

## Method and limits

- We checked 862 BTC and 264 multi-asset outcomes and fees against Gamma. The archived metadata returned a rate of 0.01 and exponent 1 for all 1,126. The December scenario uses 0.05 for BTC and 0.01 for the other coins. The formula is shares × rate × price × (1 − price). Calculations use full precision and omit rebates, market impact and exchange rounding.
- Both outcome books must have matching timestamps, positive size, valid spreads and mutually consistent best prices. Missing observations stay missing. For routine strategies, sample every second through second 120 and every five seconds thereafter. Two BTC markets had no usable paired observation on that grid. Standalone scalps use 250 ms BTC or 1 s multi-asset samples.
- Binance one-second spot bars for six assets supply features. Their timestamps mark bar opens. Only completed bars enter decisions. Market winners come from settlement. Binance prices can diverge from the Chainlink reference.
- The last 30% of distinct windows form the holdout, with no splitting of a window. Entry and exit orders wait for the next qualifying book after two seconds. Stress uses seven seconds for rule and combined runs, five for isolated scalps, plus 1¢ adverse slippage. Buys and sales require sufficient size at the top level. Real partial fills, queue ordering and cash redemption times can differ. The replay assumes settlement five minutes after close and values open positions at cost for risk checks.
- AI is a logistic model with a chronological 80/20 fit and calibration split before the holdout. Research explicitly evaluates the fitted model, independently of production activation. The original main comparison uses the same training cutoff but its original feature timing and execution code.
- The separate edge-plan revision 0ef3feb ran its five supported rule strategies with its own code and defaults. TWAP Lock and Binance Lead had no fills. Historical queue position, strike-market and weather data were unavailable. Maker, strike, weather and monitor-only arbitrage paths have no profitability estimate. No changes were made to that branch.

## Reproduce without a wallet

Run these commands from the backend directory in a Python 3.12 environment. Preparation downloads public archives and checks settlement metadata. Replay runs offline. Save each command's JSON lines separately to compare results. The two directories below are ignored by Git.

```bash
python -m pip install -r requirements.txt duckdb==2.0.1
python -m research.prepare data/market
python -m research.prepare data/multi --multi
python -m research.replay data/market
python -m research.replay data/market --current
python -m research.replay data/market --scalper-only --current
python -m research.replay data/multi --multi --current
python -m research.portfolio data/market
python -m research.portfolio data/multi --multi
python -m research.walk_forward data/market
```

For the other scenarios, omit `--current` to use archived rates, or add `--scalper-only` to isolate high-frequency strategies. To compare old revisions, run the revised script by path with `PYTHONPATH` pointing at the target checkout's backend and use `--baseline` (plus `--edge-plan` for 0ef3feb). The December scenario is deliberately fixed by date.

## Sources

- [PolyOrderBooks, BTC 250 ms L2](https://huggingface.co/datasets/polyorderbooks/polymarket-crypto-btc-5min-250ms-l2), October 3–6, 2026, and [multi-asset 1 s L2](https://huggingface.co/datasets/polyorderbooks/polymarket-crypto-5min-l2), August 23, 2026. CC BY 4.0. We filtered, paired, sampled and aggregated the observations.
- [Binance public spot data](https://github.com/binance/binance-public-data) and [Polymarket market details](https://docs.polymarket.com/market-data/market-details).
- [Polymarket fees](https://docs.polymarket.com/trading/fees), [order types](https://docs.polymarket.com/trading/place-orders) and [example BTC settlement terms](https://polymarket.com/event/btc-updown-5m-1791198900).

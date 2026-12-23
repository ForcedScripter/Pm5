# Paper replay review

**No strategy cleared the stability check.** Leave live trading off. No key is needed to reproduce the experiments or see the local review.

## Run a paired test

1. Open **Backtest** and select recorded order books. If data is missing, let the collector run until markets settle.
2. Choose the strategies and limits. Check **Compare with 5s more latency and 1¢ more slippage**. Run the backtest.
3. Compare net dollars, trade counts and maximum drawdown. The second run starts with fresh cash and risk limits. It reuses the same historical books, settings, time split and fitted model. Higher delay can cause some orders to miss, which can improve results by chance.
4. Read **Paper replay checks**. The later sample is grouped by entry time. Active days and the best day use UTC close times. The best-day check subtracts the largest daily net from the total. It does not rerun the strategy with that day missing. The flags for fewer than 100 trades or seven active days are screening heuristics. Passing those counts does not establish profitability.

The API accepts an optional `stress_test` boolean on `POST /api/backtests`. Paired runs require baseline latency at most 55 seconds and extra slippage at most $0.09. Results include `stress.overall` and `stress.later`. Older runs lack the day breakdown and paired results. Replay them to compute these fields.

## Optional OpenAI prioritization

The local checks run on the backend when you open a completed run. If you enable the reviewer and at least two checks apply, choose a focus and click **Ask AI to prioritize**. This sends one manual request. The only accepted response is the ID of an existing check. The app highlights it and retains all other checks. The model has no order tools, wallet access, settings controls or ability to change a prediction.

Use a separate project key kept on your own machine. Do not send it in chat, put it in frontend variables, save it in Git, or share your .env. For Docker Compose, add the following settings to the existing ignored .env in the project root. Keep all existing random secrets intact. Replace the two blank values locally with your key and a model ID available to your project that supports Chat Completions and strict JSON Schema outputs.

```dotenv
ALLOW_LIVE_TRADING=false
PM5_REVIEW_API_KEY=
PM5_REVIEW_MODEL=
PM5_REVIEW_DAILY_LIMIT=5
```

From the project root, run `docker compose up -d --build backend frontend` after updating to this branch. For a standalone backend launched from the backend directory, use its ignored .env and restart the process. Clear the key or set the daily limit to zero to disable the reviewer. Never replace your current MASTER_KEY or JWT_SECRET during this change.

- Only the owner of a finished run may call `POST /api/backtests/{id}/review` with a goal of `robustness`, `costs` or `downside`.
- OpenAI receives fixed instructions, check options, the goal and finite numeric summaries of simulated performance. These include dollar amounts, counts, win rate, drawdowns, fees and the best-day sensitivity. Names, user IDs, timestamps, raw trades, wallet data, free text and strategy settings stay local.
- Requests use the fixed HTTPS endpoint with storage disabled, redirects disabled, a 512 completion-token cap, a 15-second overall timeout and no automatic retries. The response is validated locally. The request limit counts attempts across all users and workers per UTC day. It depends on Redis retaining its counters. It is not a dollar cap. Rates vary by model. Provider failure or missing Redis leaves the local checks usable.
- The integration was exercised with a mock provider. No paid model call was made. Its prioritization quality has not been measured and has no effect on the simulation.

Provider references include the [Chat Completions API](https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create/) and [Structured Outputs](https://developers.openai.com/api/docs/guides/structured-outputs).

## Two additional BTC experiments

These reuse the [audit's October books and December fee assumptions](replay-audit.md). The four successive test sessions each start with $200 and fresh limits. Totals add independent session P&Ls after fees. They do not represent a single continuously funded account. The same periods informed prior research, so these are exploratory checks.

### Pause for 30 minutes after three consecutive settled losses

The paired comparison keeps the prior 24-hour model and its settings fixed. Drawdown below is the worst peak-to-trough loss within any session. Normal execution uses two seconds of latency. Stress uses seven seconds and one extra cent of slippage.

| Model | Execution | Original net | With pause | Original worst drawdown | With pause |
|---|---|---:|---:|---:|---:|
| Default | Normal | −$59.40 | −$65.19 | $51.52 | $39.86 |
| Default | Stress | −$85.55 | −$107.02 | $54.28 | $52.57 |
| Selective | Normal | −$21.85 | −$64.91 | $37.25 | $44.77 |
| Selective | Stress | −$45.34 | −$9.51 | $53.86 | $56.59 |

The pause worsened net results in three of four comparisons. In the remaining one, drawdown increased. Keep the existing defaults. [Original sessions](ai-sessions.csv) · [Cooldown sessions](cooldown.csv)

### Require positive recent performance

For each session, reserve the first 18 hours of the preceding day for fitting and calibration and the last six hours for a paper rehearsal. Both steps exclude markets whose winners would still be pending. Freeze the selective model before rehearsal. Enable the next session only after at least five rehearsal trades and a positive net at the baseline fill assumptions. Use that same decision for both execution scenarios.

All four rehearsals lost money. The rule took zero trades, missed two winning sessions and skipped two losing sessions. With the identical 18-hour model and no gate, the four sessions totaled −$22.74 over 130 normal trades and −$2.54 over 127 stressed trades. Abstaining matched the zero-trade baseline and offers no evidence of a profitable signal. [Session details](validation-gate.csv)

### Reproduction

Prepare the BTC data following the [audit instructions](replay-audit.md). Run the following from the backend directory. Both new CSV files use Unix seconds in UTC. The cooldown runner emits JSON lines with the corresponding fields.

```bash
python -m research.walk_forward data/market
python -m research.walk_forward data/market --cooldown
python -m research.validation_gate data/market
```

The most useful next input is a longer, untouched sequence of timestamped two-sided books, visible size, actual fees and verified settlement outcomes. Keep a final period sealed until the strategy and evaluation rules are frozen. Wallet credentials are unnecessary.

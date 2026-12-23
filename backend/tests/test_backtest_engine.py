import numpy as np
import pytest

from app.backtesting.engine import HistData, Round, simulate
from app.execution.fees import taker_fee
from app.schemas import RiskSettings
from app.strategies.ai.features import ArraySource
from app.strategies.catalog import defaults

WS = 1_800_000_000 - 1_800_000_000 % 300 + 36_000          # 10:00 UTC-ish, a fixed round start
RISK = RiskSettings().model_dump()


def src(ws, delta_pct, start_at=60):
    """BTC flat at 100 then jumps to 100*(1+delta) from ws+start_at."""
    ts = np.arange(ws - 3700, ws + 300)
    closes = np.where(ts >= ws + start_at, 100 * (1 + delta_pct / 100), 100.0)
    opens = np.r_[closes[0], closes[:-1]]
    opens[ts == ws] = 100.0
    return ArraySource(ts.astype(float), opens, closes)


def book(t, up_ask, depth=500.0, spread=0.01):
    return (t, round(up_ask - spread, 4), up_ask, round(1 - up_ask - spread, 4), round(1 - up_ask + spread, 4), depth, depth)


def data(books, winner="UP", delta=0.08, settled=()):
    r = Round("r1", "btc", WS, winner, "U", "D", 0.07, 1.0, "recorded", books)
    return HistData([r], {"btc": src(WS, delta)}, list(settled), 0.005)


def P(**over):
    p = defaults("custom_btc")
    p.update(over)
    return {"custom_btc": p}


def test_fill_uses_next_book_after_latency_not_the_signal_instant():
    # signal at t=100 (ask 0.50); the next book (t=105) moved to 0.515, within the 2c limit → we pay 0.515
    d = data([book(WS + 100, 0.50), book(WS + 105, 0.515), book(WS + 110, 0.515)])
    res = simulate(d, ["custom_btc"], P(), RISK, latency_s=2)
    (t,) = res["trades"]
    shares = 5 / 0.515
    fee = taker_fee(shares, 0.515)
    assert t["entry_price"] == pytest.approx(0.515) and t["pnl"] == pytest.approx(shares - 5 - fee)
    assert res["counts"]["signals"] == 1 and res["overall"]["trades"] == 1


def test_losing_round_and_fees():
    d = data([book(WS + 100, 0.50), book(WS + 105, 0.50)], winner="DOWN")
    (t,) = simulate(d, ["custom_btc"], P(), RISK)["trades"]
    assert t["result"] == "lost" and t["pnl"] == pytest.approx(-5 - taker_fee(10, 0.5))


def test_no_book_after_latency_means_no_trade():
    d = data([book(WS + 100, 0.50)])                       # signal at the last book of the round
    res = simulate(d, ["custom_btc"], P(), RISK)
    assert res["trades"] == [] and res["counts"]["missed_latency"] == 1


def test_fok_depth_and_risk_limits_are_enforced():
    d = data([book(WS + 100, 0.50, depth=3), book(WS + 105, 0.50, depth=3)])
    assert simulate(d, ["custom_btc"], P(min_depth_usd=0), RISK | {"min_liquidity_usd": 0})["counts"].get("fok_rejected_depth") == 1
    d2 = data([book(WS + 100, 0.50), book(WS + 105, 0.50)])
    r = simulate(d2, ["custom_btc"], P(), RISK | {"max_trade_usd": 2})
    assert r["trades"] == [] and r["risk_blocks"] == {"max_trade": 1}


def test_streak_context_only_uses_rounds_settled_before_now():
    p = P(streak_reversal=True, streak_length=3)
    # three UP outcomes, but the last one only becomes known AFTER this round → no reversal yet
    settled = [(WS - 1000, "btc", "UP"), (WS - 700, "btc", "UP"), (WS + 10_000, "btc", "UP")]
    d = data([book(WS + 100, 0.50), book(WS + 105, 0.50)], delta=0.0, settled=settled)
    assert simulate(d, ["custom_btc"], p, RISK)["trades"] == []
    settled[2] = (WS - 400, "btc", "UP")                    # now known in time → reversal fires (DOWN)
    d = data([book(WS + 100, 0.50), book(WS + 105, 0.50)], delta=0.0, settled=settled)
    (t,) = simulate(d, ["custom_btc"], p, RISK)["trades"]
    assert t["side"] == "DOWN"


def test_backfill_rounds_skip_depth_and_are_labelled():
    r = Round("r1", "btc", WS, "UP", "U", "D", 0.07, 1.0, "backfill",
              [(WS + 60, 0.495, 0.505, 0.495, 0.505, None, None), (WS + 120, 0.495, 0.505, 0.495, 0.505, None, None)])
    res = simulate(HistData([r], {"btc": src(WS, 0.08, start_at=30)}, [], 0.005), ["custom_btc"], P(), RISK)
    assert res["overall"]["trades"] == 1 and res["rounds"]["backfill"] == 1
    assert any("backfilled" in w for w in res["warnings"]) and "backfill" in res["by_fidelity"]


def test_price_running_past_the_limit_is_a_miss_not_a_fill():
    # signal at 0.50 with 2c slippage → limit 0.52; next book at 0.60 → no fill
    d = data([book(WS + 100, 0.50), book(WS + 105, 0.60)])
    res = simulate(d, ["custom_btc"], P(slippage=0.02), RISK)
    assert res["trades"] == [] and res["counts"]["missed_price_moved"] == 1


def test_fill_too_long_after_signal_is_missed():
    d = data([book(WS + 100, 0.50), book(WS + 140, 0.50)])            # 40s gap in recorded books
    res = simulate(d, ["custom_btc"], P(), RISK, latency_s=2)
    assert res["trades"] == [] and res["counts"]["missed_latency"] == 1


def test_backfill_fills_at_signal_price_plus_adverse_slippage():
    from app.backtesting.engine import BACKFILL_ADVERSE
    r = Round("r1", "btc", WS, "UP", "U", "D", 0.07, 1.0, "backfill",
              [(WS + 60, 0.495, 0.505, 0.495, 0.505, None, None), (WS + 120, 0.04, 0.05, 0.94, 0.96, None, None)])
    res = simulate(HistData([r], {"btc": src(WS, 0.08, start_at=30)}, [], 0.005), ["custom_btc"], P(), RISK)
    (t,) = res["trades"]
    assert t["entry_price"] == pytest.approx(0.505 + BACKFILL_ADVERSE)   # never the collapsed 5c point a minute later


def test_other_asset_cannot_fill_from_a_pre_latency_quote():
    d = data([book(WS + 100, 0.50), book(WS + 105, 0.60)])
    d.rounds.append(Round("r2", "eth", WS, "UP", "eu", "ed", 0.07, 1, "recorded", [book(WS + 102, 0.50)]))
    result = simulate(d, ["custom_btc"], P(), RISK)
    assert not result["trades"] and result["counts"]["missed_price_moved"] == 1


def test_bar_close_cannot_generate_a_signal_during_its_open_second():
    d = data([book(WS + 60.5, 0.50), book(WS + 65, 0.50)])
    result = simulate(d, ["custom_btc"], P(), RISK)
    assert not result["trades"] and result["counts"]["missed_latency"] == 1


def test_pending_settlement_cannot_fund_the_next_round():
    # Two identical entries with only enough cash for one. The first winner pays at WS+600.
    d = data([book(WS + 100, 0.50), book(WS + 105, 0.50)])
    d.rounds.append(Round("next", "btc", WS + 300, "UP", "U2", "D2", 0.07, 1, "recorded",
                          [book(WS + 400, 0.50), book(WS + 405, 0.50)]))
    ts = np.arange(WS - 3700, WS + 600)
    d.sources["btc"] = ArraySource(ts, np.full(len(ts), 100.), np.full(len(ts), 100.1))
    result = simulate(d, ["custom_btc"], P(), RISK, bankroll=6)
    assert result["risk_blocks"]["insufficient_balance"] == 1
    assert len(result["trades"]) == 1 and result["trades"][0]["closed_at"] == WS + 600


def test_extra_slippage_may_not_cross_the_signal_limit():
    d = data([book(WS + 100, 0.5), book(WS + 105, 0.52)])
    assert not simulate(d, ["custom_btc"], P(), RISK, extra_slippage=0.01)["trades"]


def test_price_improvement_does_not_trip_the_slippage_cap():
    d = data([book(WS + 100, 0.5), book(WS + 105, 0.45)])
    assert simulate(d, ["custom_btc"], P(), RISK)["trades"][0]["entry_price"] == 0.45


def test_dca_and_exits_wait_for_execution_book():
    d = data([book(WS + t, px) for t, px in [(100, .5), (105, .5), (115, .4), (120, .5), (125, .2), (130, .19)]])
    result = simulate(d, ["custom_btc"], P(), RISK)
    trade, = result["trades"]
    assert result["counts"]["missed_price_moved"] == 1
    assert trade["closed_at"] == WS + 130 and trade["result"] == "stopped"
    assert trade["shares"] == 10


def test_scalper_uses_own_ticks_fees_and_exit_latency_without_spot():
    d = data([book(WS + t, px) + (100, 100) for t, px in [
        (10, .31), (11, .28), (12, .29), (13, .29), (15, .29), (16, .25), (18, .25)]])
    d.sources.clear()
    key = "odds_scalper"
    result = simulate(d, [key], {key: defaults(key)}, RISK)
    trade, = result["trades"]
    assert trade["opened_at"] == WS + 15 and trade["closed_at"] == WS + 18
    assert trade["result"] == "sold"
    sh = 5 / .29
    assert trade["fees"] == pytest.approx(taker_fee(sh, .29) + taker_fee(sh, .24))
    assert trade["pnl"] == pytest.approx(sh * .24 - 5 - trade["fees"])
    assert result["overall"]["breakeven_win_rate"] is None
    d.rounds[0].fidelity = "backfill"
    assert not simulate(d, [key], {key: defaults(key)}, RISK)["trades"]


def test_holdout_starts_on_whole_window_even_with_gaps():
    from app.backtesting.engine import split_time
    assert split_time([0, 300, 600, 900, 90000]) == 900
    assert split_time([600]) == 900


def test_thin_exit_cannot_sell_full_position_at_top():
    d = data([book(WS + t, px) + (1, 1) for t, px in [(100, .5), (105, .5), (115, .2), (120, .2)]])
    res = simulate(d, ["custom_btc"], P(), RISK)
    assert res["counts"]["missed_exit"] == 1 and res["trades"][0]["result"] == "won"


def test_ai_does_not_trade_its_training_windows():
    class Predictor:
        def predict(self, x):
            return [.85]

    d = data([book(WS + 100, .5), book(WS + 105, .5)])
    result = simulate(d, ["ai_strat"], {"ai_strat": defaults("ai_strat")}, RISK, predictor=("walk-forward", Predictor()))
    assert not result["trades"] and not result["counts"].get("signals")


def test_paired_stress_matches_two_independent_replays():
    from app.backtesting.service import replay_scenarios

    d = data([book(WS + t, .50) for t in [100, 105, 110]])
    p = {"strategies": ["custom_btc"], "stress_test": True}
    progress = []
    result = replay_scenarios(d, p, P(), RISK, None, progress.append)
    base = simulate(d, ["custom_btc"], P(), RISK, 200, 2, 0)
    stressed = simulate(d, ["custom_btc"], P(), RISK, 200, 7, .01)
    assert result["overall"] == base["overall"]
    assert result["stress"]["overall"]["net_pnl"] == stressed["overall"]["net_pnl"]
    assert result["stress"]["overall"]["net_pnl"] < base["overall"]["net_pnl"]
    assert "equity_curve" not in result["stress"]["overall"]
    assert result["stress"]["later"] == stressed["split"]["out_of_sample"]
    assert progress == sorted(progress)
    assert replay_scenarios(d, {"strategies": ["custom_btc"]}, P(), RISK, None, progress.append) == base

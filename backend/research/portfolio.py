"""Simulate the dashboard preset and a shared bankroll with every eligible strategy."""
import argparse
import json
from pathlib import Path

from app.backtesting.engine import HistData, simulate, split_time
from app.schemas import RiskSettings
from app.strategies.catalog import CATALOG, defaults
from research.replay import ASSETS, fit, load_books, sources


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("folder", type=Path)
    ap.add_argument("--multi", action="store_true")
    args = ap.parse_args()
    rounds = load_books(args.folder, ASSETS if args.multi else ["btc"], 0, current=True)
    windows = sorted({r.ws for r in rounds})
    srcs = sources(args.folder, windows[0], windows[-1] + 300)
    split = split_time(windows)
    predictor = fit(rounds, srcs, split)
    data = HistData(rounds, srcs, [(r.ws + 600, r.asset, r.winner) for r in rounds], .005)
    keys = list(CATALOG)
    if not predictor:
        keys.remove("ai_strat")
    if not args.multi:
        keys.remove("custom_eth")
    for group in (["constellation", "custom_btc", "pocket_aces"], keys):
        for latency, slip in [(2, 0), (7, .01)]:
            res = simulate(data, group, {k: defaults(k) for k in group}, RiskSettings().model_dump(),
                           200, latency, slip, predictor)
            overall = res["overall"]
            hold = res["split"]["out_of_sample"]
            print(json.dumps(dict(strategies=group, latency=latency, slip=slip, trades=overall["trades"],
                                  pnl=overall.get("net_pnl", 0), dd=overall.get("max_drawdown", 0),
                                  oos_n=hold["trades"], oos_pnl=hold.get("net_pnl", 0),
                                  fees=overall.get("fees", 0), blocks=res["risk_blocks"])), flush=True)


if __name__ == "__main__":
    main()

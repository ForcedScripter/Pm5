"""Exploratory BTC stability check. Refit before each independent 12h paper session."""
import argparse
import json
from pathlib import Path

from app.backtesting.engine import HistData, simulate
from app.schemas import RiskSettings
from app.strategies.catalog import defaults, validate_params
from research.replay import fit, load_books, sources


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("folder", type=Path)
    ap.add_argument("--cooldown", action="store_true", help="pause 30 minutes after 3 settled losses")
    args = ap.parse_args()
    folder = args.folder
    risk = RiskSettings(loss_cooldown_s=1800 if args.cooldown else 0, consecutive_losses_for_cooldown=3)

    rounds = load_books(folder, ["btc"], 0, current=True)
    start, end = rounds[0].ws, rounds[-1].ws + 300
    srcs = sources(folder, start, end)
    for cut in range(start + 86400, end, 43200):
        train = [r for r in rounds if cut - 86400 <= r.ws and r.ws + 600 <= cut]
        _, model = fit(train, srcs, cut)
        test = [r for r in rounds if cut <= r.ws < cut + 43200]
        data = HistData(test, srcs, [], .005)
        # The entire session is unseen. Each configuration starts with a fresh account.
        for name, settings in [("default", {}), ("selective", {"min_probability": .65, "min_edge": .06, "max_spread": .01})]:
            cfg = validate_params("ai_strat", defaults("ai_strat") | settings)
            for latency, slip in [(2, 0), (7, .01)]:
                out = simulate(data, ["ai_strat"], {"ai_strat": cfg}, risk.model_dump(),
                               200, latency, slip, predictor=("prior-day", model))
                m = out["overall"]
                print(json.dumps(dict(start=cut, end=min(cut + 43200, end), train=len(train), test=len(test),
                                      name=name, cooldown_s=risk.loss_cooldown_s, latency=latency, slip=slip, trades=m["trades"],
                                      pnl=m.get("net_pnl", 0), drawdown=m.get("max_drawdown", 0),
                                      fees=m.get("fees", 0))), flush=True)


if __name__ == "__main__":
    main()

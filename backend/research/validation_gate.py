"""Test a fixed recent-performance gate against the same frozen model without it."""
import argparse
import csv
import sys
from pathlib import Path

from app.backtesting.engine import HistData, simulate
from app.schemas import RiskSettings
from app.strategies.catalog import defaults, validate_params
from research.replay import fit, load_books, sources

HOUR = 3600


def windows(rounds, cut):
    # Five-minute markets plus a five-minute embargo for outcomes.
    boundary = cut - 6 * HOUR
    train = [r for r in rounds if cut - 24 * HOUR <= r.ws and r.ws + 600 <= boundary]
    validation = [r for r in rounds if boundary <= r.ws and r.ws + 600 <= cut]
    test = [r for r in rounds if cut <= r.ws < cut + 12 * HOUR]
    return train, validation, test


def passes(m):
    return m["trades"] >= 5 and m["net_pnl"] > 0


def evaluate(rounds, srcs):
    cfg = validate_params("ai_strat", defaults("ai_strat") | {
        "min_probability": .65, "min_edge": .06, "max_spread": .01})
    start, end = rounds[0].ws, rounds[-1].ws + 300
    for cut in range(start + 24 * HOUR, end, 12 * HOUR):
        train, validation, test = windows(rounds, cut)
        fitted = fit(train, srcs, cut - 6 * HOUR)
        if not fitted:
            raise ValueError(f"insufficient training history at {cut}")

        def run(sample, delay, slip):
            return simulate(HistData(sample, srcs, [], .005), ["ai_strat"], {"ai_strat": cfg},
                            RiskSettings().model_dump(), 200, delay, slip,
                            predictor=("frozen", fitted[1]))["overall"]

        # Decision is identical for both execution scenarios and precedes both tests.
        prior = run(validation, 2, 0)
        enabled = passes(prior)
        for delay, slip in [(2, 0), (7, .01)]:
            m = run(test, delay, slip)
            net = m.get("net_pnl", 0)
            yield dict(start=cut, end=min(end, cut + 12 * HOUR), train=len(train),
                       validation=len(validation), test=len(test), prior_trades=prior["trades"],
                       prior_net=round(prior.get("net_pnl", 0), 6), enabled=enabled, latency=delay,
                       slip=slip, trades=m["trades"], net=round(net, 6),
                       drawdown=round(m.get("max_drawdown", 0), 6), fees=round(m.get("fees", 0), 6),
                       gated_trades=m["trades"] if enabled else 0, gated_net=round(net, 6) if enabled else 0)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    folder = parser.parse_args().folder
    rounds = load_books(folder, ["btc"], 0, current=True)
    srcs = sources(folder, rounds[0].ws, rounds[-1].ws + 300)
    writer = None
    for row in evaluate(rounds, srcs):
        if writer is None:
            writer = csv.DictWriter(sys.stdout, fieldnames=list(row), lineterminator="\n")
            writer.writeheader()
        writer.writerow(row)


if __name__ == "__main__":
    main()

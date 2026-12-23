"""Standalone offline tests. Run with pytest research/test_paired_study.py."""
import pytest

from research.paired_data import DAY, EARLY, END, START, batches, inputs
from research.paired_study import choose, features, fill, rank, score, trades

PAIR = ((.61, .60, 10, 30), (.40, .39, 10, 10))


def test_dates_and_ids_are_disjoint():
    ids = [{slug for _, batch in batches(b) for slug in batch} for b in [True, False]]
    assert len(ids[0]) == 61 * 288 * 2
    assert len(ids[1]) == 51 * 288 * 2
    assert not ids[0].intersection(ids[1])
    assert len(list(inputs(True))) + len(list(inputs(False))) == 448
    assert END - EARLY == 112*DAY


def test_features_ignore_future_or_same_bar_information():
    feed = {-10: (100, 100, 2), 160: (108, 105, 2)}
    x = features(0, 180, PAIR, feed)
    assert x[1] == pytest.approx(8 / (2 * 10**.5))
    for t in (170, 180, 190, 300):
        feed[t] = (1, 1, 1)
    assert features(0, 180, PAIR, feed) == x
    del feed[160]
    assert features(0, 180, PAIR, feed) is None


def test_direction_and_costs():
    x = (.4, -1, .6)
    assert choose("favorite", x, PAIR, .05, None) == 0
    assert choose("contrarian", x, PAIR, .05, None) == 1
    assert choose("trend", x, PAIR, .05, None) == 1
    assert choose("depth", x, PAIR, .05, None) == 0
    assert choose("residual", x, PAIR, .05, .65) is None
    assert choose("residual", x, PAIR, .01, .65) == 0


def test_depth_limit_and_missing_quotes():
    assert fill(PAIR[0], None, 0) is None
    assert fill(PAIR[0], (.62, .61, 6.19, 50), 0) is None
    assert fill(PAIR[0], (.63, .62, 10, 50), .01) is None
    assert fill(PAIR[0], (.62, .61, 6.20, 50), .01) == .63


def test_settlement_does_not_change_signal_or_fill():
    t = EARLY + DAY
    feed = {t-10: (100, 100, 2), t+160: (108, 105, 2)}
    books = {(t, 180): PAIR, (t, 190): PAIR}
    def one(winner):
        return {row[3]: row[5] for row in trades(books, {t: (winner, .01)}, feed, "eth", 180, True)
                if row[2] == "trend"}
    win, loss = one(True), one(False)
    assert win["normal"] == pytest.approx(3.9 - .02379)
    assert win["normal"] - loss["normal"] == pytest.approx(10)
    assert win["stress"] is None and loss["stress"] is None


def test_score_includes_nonfills_and_zero_days():
    m = score([(0, None, 0), (1, -6, .1), (DAY, 3, .1)], 0, DAY*3)
    assert m["signals"] == 3 and m["fills"] == 2
    assert m["win_rate"] == .5 and m["breakeven"] == .65
    assert m["drawdown"] == 6 and m["net"] == -3 and m["without_best"] == -6
    assert score([], 0, DAY)["breakeven"] is None


def test_rank_excludes_test_and_tiny_samples():
    def rows(rule, split, n, net):
        return [dict(asset="btc", age=180, rule=rule, split=split, fills=n, net=net, scenario=s)
                for s in ["normal", "stress"]]
    selected = rank(rows("a", "validation", 110, 4) + rows("b", "validation", 99, 100)
                    + rows("c", "test", 999, 1000))
    assert selected == ("btc", 180, "a")

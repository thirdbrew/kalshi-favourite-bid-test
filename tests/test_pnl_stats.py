import math
import random

import pytest

from ledger import config
from ledger.pnl import fill_pnl, payoff
from ledger.stats import (EventTotal, bh_reject, bootstrap_means, bootstrap_p, decide, drop_top,
                          mean_cents, percentile_ci)


def test_payoff_by_side():
    assert payoff("yes", 1.0) == 1.0 and payoff("no", 1.0) == 0.0
    assert payoff("no", 0.37) == 0.63


def test_fill_pnl_win_and_loss_with_maker_fee():
    # 10 YES at 0.70, settles YES: 10 * 0.30 = 3.00, fee ceil(0.0175*.7*.3*10) = 0.0368
    assert fill_pnl("yes", 0.70, 10, 1.0, 0.0175) == pytest.approx(3.00 - 0.0368)
    assert fill_pnl("no", 0.80, 5, 1.0, 0.0) == pytest.approx(-4.0)


def test_mean_cents_is_contract_weighted():
    ev = [EventTotal("a", 1.0, 10), EventTotal("b", -1.0, 30)]
    assert mean_cents(ev) == pytest.approx(0.0)
    assert mean_cents([EventTotal("a", 0.5, 10)]) == pytest.approx(5.0)


def test_percentile_ci_indices():
    assert percentile_ci([float(i) for i in range(2000)]) == (50.0, 1949.0)


def test_bootstrap_ci_covers_a_known_mean():
    rng = random.Random(7)
    true_cents = 2.0
    events = [EventTotal(f"e{i}", 10 * (true_cents / 100) + rng.gauss(0, 1.5), 10) for i in range(600)]
    lo, hi = percentile_ci(bootstrap_means(events))
    assert lo < true_cents < hi
    assert hi - lo < 3.0


def test_bootstrap_is_reproducible():
    events = [EventTotal(f"e{i}", i * 0.01, 10) for i in range(50)]
    assert bootstrap_means(events, n_boot=100) == bootstrap_means(events, n_boot=100)


def test_drop_top_removes_largest_absolute_pnl():
    ev = [EventTotal(str(i), p, 1) for i, p in enumerate([5, -9, 1, 2, -3, 8, 0.5])]
    assert {e.event_ticker for e in drop_top(ev)} == {"2", "6"}


def test_bootstrap_p():
    assert bootstrap_p([1.0, 2.0, 3.0, 4.0]) == 0.0
    assert bootstrap_p([-1.0, 1.0, 2.0, 3.0]) == 0.5


def test_bh_reject():
    assert bh_reject([0.01, 0.04, 0.03, 0.2], q=0.10) == [True, True, True, False]
    assert bh_reject([0.5, 0.6], q=0.10) == [False, False]


@pytest.mark.parametrize("n,lo,hi,front,drop,label", [
    (299, 1.0, 2.0, 1.0, 1.0, "INCONCLUSIVE"),  # too few events wins over everything
    (300, 0.1, 9.0, 0.5, 0.2, "PASS"),          # wide but entirely positive is a PASS
    (300, -1.0, 6.0, 1.0, 1.0, "INCONCLUSIVE"), # not a pass, half-width 3.5 > 3
    (300, -1.0, 1.0, 1.0, 1.0, "FAIL"),         # narrow around zero
    (300, 0.5, 2.0, -0.1, 1.0, "FAIL"),         # front-of-queue negative
    (300, 0.5, 2.0, 1.0, -0.1, "FAIL"),         # does not survive dropping the top 5
    (300, 0.0, 2.0, 1.0, 1.0, "FAIL"),          # lo == 0 is not > 0; half-width 1 ≤ 3
    (300, 0.5, 2.0, 0.0, 1.0, "FAIL"),          # front == 0
    (300, 0.5, 2.0, 1.0, 0.0, "FAIL"),          # drop == 0
    (300, -3.0, 3.0, 1.0, 1.0, "FAIL"),         # half-width exactly 3.0 is not > 3
    (300, -3.01, 3.0, 1.0, 1.0, "INCONCLUSIVE"), # half-width 3.005 > 3
])
def test_decide(n, lo, hi, front, drop, label):
    assert decide(n, lo, hi, front, drop) == label



def test_stats_defaults_follow_config_at_call_time(monkeypatch):
    monkeypatch.setattr(config, "DROP_TOP_EVENTS", 1)
    ev = [EventTotal(str(i), float(i), 1) for i in range(4)]
    assert len(drop_top(ev)) == 3


def test_bootstrap_is_independent_of_input_order():
    """Verify bootstrap means are identical regardless of event input order: original order, reversed, and seeded shuffle."""
    events = [EventTotal(f"e{i}", i * 0.5 - 10.0, 5 + i % 3) for i in range(200)]
    result1 = bootstrap_means(events, n_boot=300, seed=42)
    result2 = bootstrap_means(list(reversed(events)), n_boot=300, seed=42)
    shuffled = events[:]
    random.Random(7).shuffle(shuffled)
    result3 = bootstrap_means(shuffled, n_boot=300, seed=42)
    assert result1 == result2
    assert result1 == result3


def test_drop_top_breaks_ties_by_ticker():
    """Verify ties in absolute P&L are broken by ticker alphabetically."""
    # Create events where "a" and "b" both have abs pnl = 10 (tied for largest), drop k=1
    ev_order1 = [EventTotal("x", 3.0, 1), EventTotal("b", 10.0, 1), EventTotal("a", 10.0, 1)]
    ev_order2 = [EventTotal("a", 10.0, 1), EventTotal("x", 3.0, 1), EventTotal("b", 10.0, 1)]
    # "a" should be removed regardless of input order (it comes first alphabetically)
    result1 = drop_top(ev_order1, k=1)
    result2 = drop_top(ev_order2, k=1)
    assert {e.event_ticker for e in result1} == {"x", "b"}
    assert {e.event_ticker for e in result2} == {"x", "b"}


def test_bootstrap_p_is_nan_when_resamples_are_nan():
    """Verify bootstrap_p returns NaN when any input value is NaN."""
    result = bootstrap_p([float("nan")] * 10)
    assert math.isnan(result)


def test_bh_is_step_up():
    """Verify Benjamini-Hochberg step-up procedure with specific thresholds."""
    assert bh_reject([0.03, 0.06, 0.07, 0.08], q=0.10) == [True, True, True, True]


GOLDEN_EVENTS = [EventTotal(f"e{i:02d}", (i % 7 - 3) * 0.1, 1 + i % 4) for i in range(40)]


def test_bootstrap_stream_golden_values():
    """Pins the RNG stream (random.Random(BOOT_SEED), one randrange(n) per draw over ticker-sorted
    events) and the registered 2,000-resample interval. Values computed once with this code on
    Python 3.12.7; a change here changes every readout's interval."""
    first = bootstrap_means(GOLDEN_EVENTS, n_boot=50)[:3]
    assert [round(m, 10) for m in first] == [-3.6263736264, -2.4489795918, -2.4137931034]
    lo, hi = percentile_ci(bootstrap_means(GOLDEN_EVENTS))
    assert (round(lo, 10), round(hi, 10)) == (-3.1313131313, 2.0183486239)


def test_bootstrap_resamples_are_contract_weighted():
    """Each resample mean is 100 * sum(pnl) / sum(qty) over the drawn events, not the mean of
    per-event cents. Seed 4 draws both events, where the two definitions differ (10 vs 50)."""
    events = [EventTotal("b", 0.0, 9), EventTotal("a", 1.0, 1)]  # 0 ¢ on 9 contracts, 100 ¢ on 1
    rng = random.Random(4)
    canonical = sorted(events, key=lambda e: e.event_ticker)
    draws = [canonical[rng.randrange(len(canonical))] for _ in canonical]
    assert {e.event_ticker for e in draws} == {"a", "b"}, "seed must draw both events"
    weighted = 100 * sum(e.pnl for e in draws) / sum(e.qty for e in draws)
    per_event = sum(100 * e.pnl / e.qty for e in draws) / len(draws)
    got = bootstrap_means(events, n_boot=1, seed=4)[0]
    assert got == pytest.approx(weighted) == pytest.approx(10.0)
    assert got != pytest.approx(per_event)

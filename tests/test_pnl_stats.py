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
])
def test_decide(n, lo, hi, front, drop, label):
    assert decide(n, lo, hi, front, drop) == label



def test_stats_defaults_follow_config_at_call_time(monkeypatch):
    monkeypatch.setattr(config, "DROP_TOP_EVENTS", 1)
    ev = [EventTotal(str(i), float(i), 1) for i in range(4)]
    assert len(drop_top(ev)) == 3

from datetime import datetime, timedelta, timezone

import pytest

from ledger.fills import parse_trade, replay_bid
from tests.fakes import trade

START = datetime(2026, 10, 26, 14, 0, tzinfo=timezone.utc)
END = START + timedelta(hours=24)


def at(minutes):
    return (START + timedelta(minutes=minutes)).isoformat().replace("+00:00", "Z")


def run(side, price, raw, size=10.0):
    return replay_bid(side, price, size, START, END, [parse_trade(t) for t in raw])


def test_no_trades_no_fill():
    r = run("yes", 0.70, [])
    assert (r.qty_cons, r.qty_front, r.first_fill_ts_cons, r.n_window_trades) == (0, 0, None, 0)


def test_print_exactly_at_bid_fills_front_of_queue_only():
    r = run("yes", 0.70, [trade(at(5), 0.70, 3, "no")])
    assert (r.qty_cons, r.qty_front) == (0, 3)
    assert r.first_fill_ts_front == START + timedelta(minutes=5)


def test_trade_through_fills_only_the_volume_that_traded_through():
    r = run("yes", 0.70, [trade(at(5), 0.69, 4, "no")])
    assert (r.qty_cons, r.qty_front) == (4, 4)


def test_fills_cap_at_size_and_accumulate_in_time_order():
    r = run("yes", 0.70, [trade(at(9), 0.68, 8, "no"), trade(at(1), 0.69, 6, "no")])
    assert (r.qty_cons, r.qty_front) == (10, 10)
    assert r.first_fill_ts_cons == START + timedelta(minutes=1)


def test_wrong_taker_side_never_fills_a_yes_bid():
    r = run("yes", 0.70, [trade(at(5), 0.60, 5, "yes")])
    assert (r.qty_cons, r.qty_front, r.n_window_trades) == (0, 0, 1)


def test_no_bid_mirrors_yes_bid():
    # NO bid at 0.80 == YES price 0.20. A taker going long YES at YES 0.21 trades NO at 0.79: through.
    r = run("no", 0.80, [trade(at(5), 0.21, 2, "yes"), trade(at(6), 0.20, 1, "yes"), trade(at(7), 0.21, 9, "no")])
    assert (r.qty_cons, r.qty_front) == (2, 3)


def test_block_trades_and_out_of_window_trades_ignored():
    outside = (START - timedelta(minutes=1)).isoformat().replace("+00:00", "Z")
    r = run("yes", 0.70, [trade(at(5), 0.60, 5, "no", is_block=True), trade(outside, 0.60, 5, "no"),
                          trade(END.isoformat().replace("+00:00", "Z"), 0.60, 5, "no")])
    assert (r.qty_cons, r.qty_front, r.n_window_trades) == (0, 0, 0)


def test_fractional_counts():
    r = run("yes", 0.70, [trade(at(5), 0.69, 0.33, "no")])
    assert r.qty_cons == 0.33


def test_hitting_side_prints_above_the_bid_fill_nothing():
    # YES bid 0.70: a taker going long NO at YES 0.71 traded above the bid, never reaching it.
    r = run("yes", 0.70, [trade(at(5), 0.71, 5, "no")])
    assert (r.qty_cons, r.qty_front, r.n_window_trades) == (0, 0, 1)
    # NO bid 0.80: a taker going long YES at YES 0.19 traded NO at 0.81, above the bid.
    r = run("no", 0.80, [trade(at(5), 0.19, 5, "yes")])
    assert (r.qty_cons, r.qty_front, r.n_window_trades) == (0, 0, 1)


def test_conservative_and_front_caps_are_independent():
    # At-bid prints totalling 10 saturate front-of-queue first; a later through print still fills cons.
    r = run("yes", 0.70, [trade(at(1), 0.70, 6, "no"), trade(at(2), 0.70, 4, "no"), trade(at(3), 0.69, 4, "no")])
    assert (r.qty_cons, r.qty_front) == (4, 10)
    assert r.first_fill_ts_front == START + timedelta(minutes=1)
    assert r.first_fill_ts_cons == START + timedelta(minutes=3)
    assert r.first_fill_ts_front < r.first_fill_ts_cons


def test_trade_exactly_at_start_counts():
    r = run("yes", 0.70, [trade(at(0), 0.69, 2, "no")])
    assert (r.qty_cons, r.qty_front, r.n_window_trades) == (2, 2, 1)
    assert r.first_fill_ts_cons == START


def test_side_must_be_lower_case_yes_or_no():
    with pytest.raises(ValueError, match="side must be 'yes' or 'no', got 'YES'"):
        run("YES", 0.70, [trade(at(5), 0.69, 2, "no")])


def test_float_noise_in_the_bid_price_does_not_move_the_at_bid_line():
    # A NO bid computed as 1 - 0.07 is 0.9299999999999999; a NO print at 0.93 is at the bid.
    price = 1 - 0.07
    assert price != 0.93
    r = run("no", price, [trade(at(5), 0.07, 3, "yes")])
    assert (r.qty_cons, r.qty_front) == (0, 3)

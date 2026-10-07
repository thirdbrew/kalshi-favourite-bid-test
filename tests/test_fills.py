from datetime import datetime, timedelta, timezone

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

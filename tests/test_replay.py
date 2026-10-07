import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from ledger import replay
from ledger.clock import iso, parse_ts
from ledger.fees import FeeSchedule, FeeState
from ledger.fills import parse_trade, replay_bid
from ledger.kalshi import KalshiError
from ledger.store import BID_FIELDS, Store
from tests.fakes import FakeClient, trade

SCAN = datetime(2026, 10, 26, 14, 0, tzinfo=timezone.utc)
D = date(2026, 10, 26)
FIXTURE = Path(__file__).parent / "fixtures" / "reference_trades.json"


def bid(ticker, side="yes", price="0.7000", expires=SCAN + timedelta(hours=24), series="KXS", ev="KXS-1"):
    return {f: "" for f in BID_FIELDS} | {
        "bid_id": f"2026-10-26:{ticker}", "period": "p1", "scan_ts": iso(SCAN), "event_ticker": ev,
        "series_ticker": series, "category": "Financials", "market_ticker": ticker,
        "close_ts": iso(SCAN + timedelta(days=3)), "expires_ts": iso(expires), "side": side,
        "price": price, "fav_best_ask": "0.7200", "size": "10"}


def trades_route(by_ticker):
    def handler(params):
        return {"trades": by_ticker.get(params["ticker"], []), "cursor": ""}
    return handler


def client_for(by_ticker, cutoff="2026-08-05T00:00:00Z"):
    return FakeClient({"/historical/cutoff": {"trades_created_ts": cutoff},
                       "/markets/trades": trades_route(by_ticker),
                       "/historical/trades": trades_route(by_ticker)})


def fees_with_maker_fee():
    return FeeSchedule({"KXS": [(datetime(2026, 1, 1, tzinfo=timezone.utc),
                                 FeeState("quadratic_with_maker_fees", 1.0))]}, {}, {})


def test_replays_expired_bids_and_records_fee_state(tmp_path):
    store = Store(tmp_path)
    store.write_bids(D, [bid("A"), bid("B")])
    t = iso(SCAN + timedelta(minutes=30))
    client = client_for({"A": [trade(t, 0.69, 4, "no")]})
    now = SCAN + timedelta(hours=25)
    assert replay.run(client, store, fees_with_maker_fee(), now, []) == 2
    fills = store.read_fills(D)
    a, b = fills["2026-10-26:A"], fills["2026-10-26:B"]
    assert (a["qty_cons"], a["qty_front"], a["first_fill_ts_cons"]) == ("4", "4", t)
    assert a["maker_coef_cons"] == "0.017500" and a["tape_source"] == "live" and a["replay_ts"] == iso(now)
    assert (b["qty_cons"], b["qty_front"], b["maker_coef_cons"]) == ("0", "0", "")


def test_bids_still_alive_are_left_for_later(tmp_path):
    store = Store(tmp_path)
    store.write_bids(D, [bid("A")])
    assert replay.run(client_for({}), store, fees_with_maker_fee(), SCAN + timedelta(hours=23), []) == 0
    assert store.read_fills(D) == {}


def test_already_replayed_bids_are_not_fetched_again(tmp_path):
    store = Store(tmp_path)
    store.write_bids(D, [bid("A")])
    now = SCAN + timedelta(hours=25)
    replay.run(client_for({}), store, fees_with_maker_fee(), now, [])
    client = client_for({})
    assert replay.run(client, store, fees_with_maker_fee(), now, []) == 0
    assert [c[0] for c in client.calls] == ["/historical/cutoff"]


def test_fetch_failure_is_recorded_and_other_bids_continue(tmp_path):
    store = Store(tmp_path)
    store.write_bids(D, [bid("A"), bid("B")])

    def flaky(params):
        if params["ticker"] == "A":
            return KalshiError("boom")
        return {"trades": [], "cursor": ""}
    client = FakeClient({"/historical/cutoff": {"trades_created_ts": "2026-08-05T00:00:00Z"},
                         "/markets/trades": flaky})
    errors = []
    assert replay.run(client, store, fees_with_maker_fee(), SCAN + timedelta(hours=25), errors) == 1
    assert len(errors) == 1 and "2026-10-26:A" in errors[0]
    assert set(store.read_fills(D)) == {"2026-10-26:B"}


def test_window_before_cutoff_uses_historical_endpoint():
    client = client_for({"A": [trade(iso(SCAN + timedelta(minutes=1)), 0.69, 1, "no")]})
    cutoff = SCAN + timedelta(hours=12)
    trades, source = replay.fetch_trades(client, "A", SCAN, SCAN + timedelta(hours=24), cutoff)
    assert source == "mixed"
    assert [c[0] for c in client.calls] == ["/historical/trades", "/markets/trades"]
    assert len(trades) == 1  # the same trade_id from both endpoints is counted once


def independent_fill(side, price, size, start, end, raw):
    """A second, deliberately different implementation of R4 used to cross-check replay_bid."""
    hitting = "no" if side == "yes" else "yes"
    key = "yes_price_dollars" if side == "yes" else "no_price_dollars"
    rows = [r for r in raw if not r["is_block_trade"] and r["taker_outcome_side"] == hitting
            and start <= parse_ts(r["created_time"]) < end]
    through = sum(float(r["count_fp"]) for r in rows if float(r[key]) < price)
    at_or_through = sum(float(r["count_fp"]) for r in rows if float(r[key]) <= price)
    return round(min(size, through), 2), round(min(size, at_or_through), 2)


@pytest.mark.skipif(not FIXTURE.exists(), reason="fixture not captured yet")
@pytest.mark.parametrize("size", [10.0, 1e9])
def test_real_trade_record_matches_independent_implementation(size):
    fx = json.loads(FIXTURE.read_text())
    start, end = parse_ts(fx["start"]), parse_ts(fx["end"])
    got = replay_bid(fx["side"], fx["price"], size, start, end, [parse_trade(t) for t in fx["trades"]])
    want_cons, want_front = independent_fill(fx["side"], fx["price"], size, start, end, fx["trades"])
    assert (got.qty_cons, got.qty_front) == (want_cons, want_front)
    assert got.qty_cons <= got.qty_front
    if size == 1e9:
        assert got.qty_front > 0, "fixture should contain at least one fill"

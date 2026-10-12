import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from ledger import replay
from ledger.clock import iso, parse_ts
from ledger.fees import FeeSchedule, FeeState
from ledger.fills import parse_trade, replay_bid
from ledger.kalshi import KalshiError, NotFound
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


def test_malformed_trade_is_isolated(tmp_path):
    store = Store(tmp_path)
    store.write_bids(D, [bid("A"), bid("B")])
    # Trade for A is missing count_fp, will raise KeyError when parsed
    bad_trade = trade(iso(SCAN + timedelta(minutes=30)), 0.69, 4, "no")
    del bad_trade["count_fp"]
    client = client_for({"A": [bad_trade], "B": [trade(iso(SCAN + timedelta(minutes=30)), 0.70, 5, "no")]})
    errors = []
    now = SCAN + timedelta(hours=25)
    assert replay.run(client, store, fees_with_maker_fee(), now, errors) == 1
    assert len(errors) == 1 and "2026-10-26:A" in errors[0]
    fills = store.read_fills(D)
    assert "2026-10-26:A" not in fills
    assert "2026-10-26:B" in fills


def test_aborts_after_consecutive_failures(tmp_path):
    store = Store(tmp_path)
    store.write_bids(D, [bid(chr(65 + i)) for i in range(7)])  # A, B, C, D, E, F, G

    def always_fails(params):
        return KalshiError("down")

    client = FakeClient({"/historical/cutoff": {"trades_created_ts": "2026-08-05T00:00:00Z"},
                         "/markets/trades": always_fails})
    errors = []
    now = SCAN + timedelta(hours=25)
    assert replay.run(client, store, fees_with_maker_fee(), now, errors, max_consecutive_failures=5) == 0
    # Should have called /markets/trades exactly 5 times before aborting
    market_calls = [c for c in client.calls if c[0] == "/markets/trades"]
    assert len(market_calls) == 5
    # Last error should be the abort message
    assert any("aborted after 5 consecutive failures" in e for e in errors)


def test_failed_bid_is_retried_next_run(tmp_path):
    store = Store(tmp_path)
    store.write_bids(D, [bid("A")])

    def flaky(params):
        return KalshiError("temporary outage")

    client = FakeClient({"/historical/cutoff": {"trades_created_ts": "2026-08-05T00:00:00Z"},
                         "/markets/trades": flaky})
    errors = []
    now = SCAN + timedelta(hours=25)
    assert replay.run(client, store, fees_with_maker_fee(), now, errors) == 0
    assert "2026-10-26:A" not in store.read_fills(D)

    # Second run with healthy client
    client2 = client_for({"A": [trade(iso(SCAN + timedelta(minutes=30)), 0.69, 4, "no")]})
    errors2 = []
    assert replay.run(client2, store, fees_with_maker_fee(), now, errors2) == 1
    assert "2026-10-26:A" in store.read_fills(D)


def test_rows_are_flushed_in_chunks(tmp_path):
    store = Store(tmp_path)
    store.write_bids(D, [bid(chr(65 + i)) for i in range(5)])  # A, B, C, D, E

    # Track append_fills calls
    original_append = store.append_fills
    append_calls = []

    def tracking_append(d, rows):
        append_calls.append((d, len(rows)))
        return original_append(d, rows)

    store.append_fills = tracking_append

    client = client_for({chr(65 + i): [trade(iso(SCAN + timedelta(minutes=30)), 0.69, float(i + 1), "no")]
                         for i in range(5)})
    errors = []
    now = SCAN + timedelta(hours=25)
    assert replay.run(client, store, fees_with_maker_fee(), now, errors, flush_every=2) == 5

    # Should have flushed at least 3 times: after 2, after 4, and after all 5
    assert len(append_calls) >= 3
    # Verify all 5 rows exist
    fills = store.read_fills(D)
    assert len(fills) == 5


def test_maker_coef_uses_first_fill_time(tmp_path):
    store = Store(tmp_path)
    store.write_bids(D, [bid("A")])

    # Fee schedule: starts as quadratic, switches to quadratic_with_maker_fees at SCAN + 1h
    fees = FeeSchedule(
        {"KXS": [
            (datetime(2026, 1, 1, tzinfo=timezone.utc), FeeState("quadratic", 1.0)),
            (SCAN + timedelta(hours=1), FeeState("quadratic_with_maker_fees", 1.0))
        ]},
        {}, {}
    )

    # Bid A: scan at SCAN, expires at SCAN + 24h, price 0.70
    # Trade 1: at SCAN + 30min (before fee switch), exactly at price (front-of-queue)
    # Trade 2: at SCAN + 2h (after fee switch), below price (conservative)
    t1 = iso(SCAN + timedelta(minutes=30))
    t2 = iso(SCAN + timedelta(hours=2))

    client = client_for({"A": [
        trade(t1, 0.70, 5, "no"),  # exactly at price, so front-of-queue
        trade(t2, 0.69, 3, "no"),  # below price, so conservative
    ]})

    now = SCAN + timedelta(hours=25)
    assert replay.run(client, store, fees, now, []) == 1

    fills = store.read_fills(D)
    a = fills["2026-10-26:A"]

    # first_fill_ts_front should be at t1 (0.70 exactly)
    # first_fill_ts_cons should be at t2 (0.69 < 0.70)
    assert a["first_fill_ts_front"] == t1
    assert a["first_fill_ts_cons"] == t2
    # maker_coef_front uses t1 (before switch): quadratic, no maker fees → "0.000000"
    assert a["maker_coef_front"] == "0.000000"
    # maker_coef_cons uses t2 (after switch): quadratic_with_maker_fees → "0.017500"
    assert a["maker_coef_cons"] == "0.017500"


def test_deterministic_failures_do_not_spend_the_failure_budget(tmp_path):
    """Five bad bids at the head of the due list (malformed trades, a 404) must not stop the
    healthy bids behind them: only transient failures count toward the abort."""
    store = Store(tmp_path)
    store.write_bids(D, [bid(chr(65 + i)) for i in range(7)])  # A..E bad, F and G healthy
    t = iso(SCAN + timedelta(minutes=30))
    malformed = trade(t, 0.69, 4, "no")
    del malformed["count_fp"]  # KeyError in parse_trade

    def route(params):
        if params["ticker"] == "E":
            return NotFound("404 /markets/trades")
        if params["ticker"] in "ABCD":
            return {"trades": [malformed], "cursor": ""}
        return {"trades": [trade(t, 0.69, 4, "no")], "cursor": ""}

    client = FakeClient({"/historical/cutoff": {"trades_created_ts": "2026-08-05T00:00:00Z"},
                         "/markets/trades": route})
    errors = []
    now = SCAN + timedelta(hours=25)
    assert replay.run(client, store, fees_with_maker_fee(), now, errors, max_consecutive_failures=5) == 2
    assert set(store.read_fills(D)) == {"2026-10-26:F", "2026-10-26:G"}
    assert len(errors) == 5 and not any("aborted" in e for e in errors)


def test_deterministic_failure_does_not_reset_the_failure_budget(tmp_path):
    store = Store(tmp_path)
    store.write_bids(D, [bid(chr(65 + i)) for i in range(7)])  # A-D down, E malformed, F down, G never reached
    malformed = trade(iso(SCAN + timedelta(minutes=30)), 0.69, 4, "no")
    del malformed["count_fp"]

    def route(params):
        if params["ticker"] == "E":
            return {"trades": [malformed], "cursor": ""}
        return KalshiError("down")

    client = FakeClient({"/historical/cutoff": {"trades_created_ts": "2026-08-05T00:00:00Z"},
                         "/markets/trades": route})
    errors = []
    now = SCAN + timedelta(hours=25)
    assert replay.run(client, store, fees_with_maker_fee(), now, errors, max_consecutive_failures=5) == 0
    assert [c[1]["ticker"] for c in client.calls if c[0] == "/markets/trades"] == list("ABCDEF")
    assert errors[-1].startswith("replay: aborted after 5 consecutive failures")

from datetime import date, datetime, timedelta, timezone

import pytest

from ledger import scan
from ledger.clock import iso
from ledger.store import Store
from tests.fakes import FakeClient, event, market

NOW = datetime(2026, 10, 26, 14, 2, tzinfo=timezone.utc)  # 10:02 ET


def events_route():
    soon = iso(NOW + timedelta(hours=8))
    later = iso(NOW + timedelta(days=5))
    return {"events": [
        event("EV-FIN", "KXFIN", "Financials", [
            market("EV-FIN-A", 0.70, 0.72, later), market("EV-FIN-B", 0.10, 0.12, soon),
            market("EV-FIN-C", 0.30, 0.60, later)]),           # C: favourite bid 0.40 -> excluded
        event("EV-SPORT", "KXNFL", "Sports", [market("EV-SPORT-A", 0.70, 0.72, later)]),
    ], "cursor": ""}


def test_scan_writes_one_bid_per_sampled_market(tmp_path):
    store = Store(tmp_path)
    client = FakeClient({"/events": events_route()})
    n = scan.run(client, store, NOW, "p1")
    rows = {r["market_ticker"]: r for r in store.read_bids(date(2026, 10, 26))}
    assert n == 2 and set(rows) == {"EV-FIN-A", "EV-FIN-B"}
    a, b = rows["EV-FIN-A"], rows["EV-FIN-B"]
    assert a["bid_id"] == "2026-10-26:EV-FIN-A" and a["period"] == "p1" and a["scan_ts"] == iso(NOW)
    assert (a["side"], a["price"], a["fav_best_ask"], a["size"]) == ("yes", "0.7000", "0.7200", "10")
    assert a["event_ticker"] == "EV-FIN" and a["series_ticker"] == "KXFIN" and a["category"] == "Financials"
    assert a["expires_ts"] == iso(NOW + timedelta(hours=24))
    assert (b["side"], b["price"]) == ("no", "0.8800")
    assert b["fav_best_ask"] == "0.9000"
    assert b["expires_ts"] == b["close_ts"] == iso(NOW + timedelta(hours=8))  # closes before 24h


def test_scan_requests_open_events_with_markets(tmp_path):
    client = FakeClient({"/events": events_route()})
    scan.run(client, Store(tmp_path), NOW, "p1")
    assert client.calls[0] == ("/events", {"status": "open", "with_nested_markets": "true", "limit": 200})


def test_malformed_market_is_skipped_and_reported(tmp_path):
    """Malformed markets are skipped; one error message per scan."""
    later = iso(NOW + timedelta(days=5))
    # One market missing close_time (bad), one with non-numeric price string (bad), one good
    bad_events = {"events": [
        event("EV-FIN", "KXFIN", "Financials", [
            market("EV-FIN-GOOD", 0.70, 0.72, later),  # good
            {"ticker": "EV-FIN-BAD1", "status": "active", "yes_bid_dollars": 0.10, "yes_ask_dollars": 0.12}  # missing close_time
        ]),
        event("EV-OTHER", "KXOTHER", "Economics", [
            {"ticker": "EV-OTHER-BAD", "status": "active", "yes_bid_dollars": "abc", "yes_ask_dollars": 0.70, "close_time": later}  # bad price
        ]),
    ], "cursor": ""}

    store = Store(tmp_path)
    client = FakeClient({"/events": bad_events})
    errors = []
    n = scan.run(client, store, NOW, "p1", errors=errors)

    rows = store.read_bids(date(2026, 10, 26))
    assert n == 1 and len(rows) == 1
    assert rows[0]["market_ticker"] == "EV-FIN-GOOD"
    assert len(errors) == 1
    assert errors[0].startswith("scan: skipped 2 malformed market(s); first:")


def test_duplicate_market_tickers_bid_once(tmp_path):
    """Same market in response twice → one bid row."""
    later = iso(NOW + timedelta(days=5))
    dup_events = {"events": [
        event("EV-FIN", "KXFIN", "Financials", [market("EV-FIN-A", 0.70, 0.72, later)]),
        event("EV-FIN", "KXFIN", "Financials", [market("EV-FIN-A", 0.70, 0.72, later)]),  # duplicate
    ], "cursor": ""}

    store = Store(tmp_path)
    client = FakeClient({"/events": dup_events})
    n = scan.run(client, store, NOW, "p1")

    rows = store.read_bids(date(2026, 10, 26))
    assert n == 1 and len(rows) == 1
    assert rows[0]["market_ticker"] == "EV-FIN-A"


def test_no_eligible_markets_raises_and_writes_nothing(tmp_path):
    """Only ineligible markets → RuntimeError, no bid file."""
    later = iso(NOW + timedelta(days=5))
    # EV-FIN-C has favourite bid of 0.40 (excluded per test comment)
    no_eligible = {"events": [
        event("EV-FIN", "KXFIN", "Financials", [market("EV-FIN-C", 0.30, 0.60, later)])
    ], "cursor": ""}

    store = Store(tmp_path)
    client = FakeClient({"/events": no_eligible})

    with pytest.raises(RuntimeError, match="scan found no eligible markets"):
        scan.run(client, store, NOW, "p1")

    assert not store.has_bids(date(2026, 10, 26))

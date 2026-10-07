from datetime import date, datetime, timedelta, timezone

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
    assert a["expires_ts"] == iso(NOW + timedelta(hours=24))
    assert (b["side"], b["price"]) == ("no", "0.8800")
    assert b["expires_ts"] == b["close_ts"] == iso(NOW + timedelta(hours=8))  # closes before 24h


def test_scan_requests_open_events_with_markets(tmp_path):
    client = FakeClient({"/events": events_route()})
    scan.run(client, Store(tmp_path), NOW, "p1")
    assert client.calls[0] == ("/events", {"status": "open", "with_nested_markets": "true", "limit": 200})

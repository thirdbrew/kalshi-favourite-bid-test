from datetime import date, datetime, timedelta, timezone

from ledger import settle
from ledger.clock import iso
from ledger.kalshi import KalshiError, NotFound
from ledger.store import BID_FIELDS, Store
from tests.fakes import FakeClient

D = date(2026, 10, 26)
NOW = datetime(2026, 11, 5, 15, 0, tzinfo=timezone.utc)


def mkt(ticker, status="finalized", result="yes", value="1.0000", settlement_ts="2026-11-01T12:00:00Z"):
    return {"market": {"ticker": ticker, "status": status, "result": result,
                       "settlement_value_dollars": value, "settlement_ts": settlement_ts}}


def test_settlement_row_settled_voided_and_pending():
    assert settle.settlement_row(mkt("A")["market"]) == {
        "market_ticker": "A", "status": "settled", "result": "yes", "yes_value": "1.0000",
        "settled_ts": "2026-11-01T12:00:00Z"}
    assert settle.settlement_row(mkt("B", result="no", value="0.0000")["market"])["yes_value"] == "0.0000"
    assert settle.settlement_row(mkt("S", result="scalar", value="0.3700")["market"])["yes_value"] == "0.3700"
    assert settle.settlement_row(mkt("V", result="", value="")["market"])["status"] == "voided"
    assert settle.settlement_row(mkt("P", status="determined")["market"]) is None
    assert settle.settlement_row(mkt("Q", settlement_ts="")["market"]) is None


def seed(store, tickers_qty):
    rows, fills = [], []
    for t, q in tickers_qty.items():
        rows.append({f: "" for f in BID_FIELDS} | {"bid_id": f"2026-10-26:{t}", "market_ticker": t,
                                                   "close_ts": "2026-11-01T00:00:00Z"})
        fills.append({"bid_id": f"2026-10-26:{t}", "qty_cons": "0", "qty_front": q})
    store.write_bids(D, rows)
    store.append_fills(D, fills)


def test_only_filled_unsettled_markets_are_checked(tmp_path):
    store = Store(tmp_path)
    seed(store, {"A": "3", "B": "0"})
    client = FakeClient({"/markets/A": mkt("A")})
    assert settle.run(client, store, NOW, []) == 1
    assert [c[0] for c in client.calls] == ["/markets/A"]
    assert settle.run(FakeClient({}), store, NOW, []) == 0  # already settled: no request


def test_falls_back_to_historical_market(tmp_path):
    store = Store(tmp_path)
    seed(store, {"A": "3"})
    client = FakeClient({"/markets/A": NotFound("404"), "/historical/markets/A": mkt("A", result="no", value="0")})
    assert settle.run(client, store, NOW, []) == 1
    assert store.read_settlements()["A"]["yes_value"] == "0.0000"


def test_open_markets_are_checked_one_day_in_seven_unless_full(tmp_path):
    close_future = NOW + timedelta(days=20)
    due = [settle.due_today(f"T{i}", close_future, NOW) for i in range(70)]
    assert 0 < sum(due) < 70
    assert settle.due_today("T1", NOW - timedelta(hours=1), NOW)  # closed: always due


def test_malformed_market_is_isolated(tmp_path):
    store = Store(tmp_path)
    seed(store, {"A": "3", "B": "2"})
    # A returns malformed settlement_value_dollars; B is normal
    client = FakeClient({
        "/markets/A": mkt("A", value="abc"),  # will raise ValueError in settlement_row
        "/markets/B": mkt("B")
    })
    errors = []
    assert settle.run(client, store, NOW, errors) == 1
    assert len(errors) == 1
    assert "settle A:" in errors[0]
    # Only B should be in settlements
    settlements = store.read_settlements()
    assert "B" in settlements
    assert "A" not in settlements


def test_settle_aborts_after_consecutive_failures(tmp_path):
    store = Store(tmp_path)
    # Seven filled pending markets
    seed(store, {f"T{i}": "1" for i in range(7)})
    # All return KalshiError
    client = FakeClient({f"/markets/T{i}": KalshiError("down") for i in range(7)})
    errors = []
    assert settle.run(client, store, NOW, errors, full=True, max_consecutive_failures=5) == 0
    # Should have made exactly 5 requests
    assert len(client.calls) == 5
    # Last error should be the abort message
    assert errors[-1].startswith("settle: aborted after 5 consecutive failures")


def test_deterministic_failures_do_not_spend_the_failure_budget(tmp_path):
    store = Store(tmp_path)
    seed(store, {f"T{i}": "1" for i in range(7)})  # sorted: T0..T6
    routes = {f"/markets/T{i}": mkt(f"T{i}", value="abc") for i in range(4)}  # malformed settlement value
    routes |= {"/markets/T4": NotFound("404"), "/historical/markets/T4": NotFound("404")}  # gone everywhere
    routes |= {"/markets/T5": mkt("T5"), "/markets/T6": mkt("T6")}
    errors = []
    assert settle.run(FakeClient(routes), store, NOW, errors, full=True, max_consecutive_failures=5) == 2
    assert set(store.read_settlements()) == {"T5", "T6"}
    assert len(errors) == 5 and not any("aborted" in e for e in errors)


def test_deterministic_failure_does_not_reset_the_failure_budget(tmp_path):
    store = Store(tmp_path)
    seed(store, {f"T{i}": "1" for i in range(7)})
    routes = {f"/markets/T{i}": KalshiError("down") for i in range(7)}
    routes["/markets/T4"] = mkt("T4", value="abc")  # deterministic, between transient failures
    client = FakeClient(routes)
    errors = []
    assert settle.run(client, store, NOW, errors, full=True, max_consecutive_failures=5) == 0
    assert [c[0] for c in client.calls] == [f"/markets/T{i}" for i in range(6)]  # T6 never reached
    assert errors[-1].startswith("settle: aborted after 5 consecutive failures")

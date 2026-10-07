from datetime import date

import pytest

from ledger.store import BID_FIELDS, Store

D = date(2026, 10, 26)


def bid(i):
    return {f: "" for f in BID_FIELDS} | {"bid_id": f"2026-10-26:M{i}", "market_ticker": f"M{i}"}


def test_bids_round_trip_and_are_never_rewritten(tmp_path):
    s = Store(tmp_path)
    s.write_bids(D, [bid(1), bid(2)])
    assert s.has_bids(D)
    assert [b["bid_id"] for b in s.read_bids(D)] == ["2026-10-26:M1", "2026-10-26:M2"]
    with pytest.raises(FileExistsError):
        s.write_bids(D, [bid(3)])


def test_bid_dates_sorted(tmp_path):
    s = Store(tmp_path)
    s.write_bids(date(2026, 10, 27), [bid(1)])
    s.write_bids(D, [bid(1)])
    assert s.bid_dates() == [D, date(2026, 10, 27)]


def test_fills_append_skips_existing_bid_ids(tmp_path):
    s = Store(tmp_path)
    s.append_fills(D, [{"bid_id": "a", "qty_cons": "1"}])
    s.append_fills(D, [{"bid_id": "a", "qty_cons": "9"}, {"bid_id": "b", "qty_cons": "2"}])
    fills = s.read_fills(D)
    assert fills["a"]["qty_cons"] == "1" and fills["b"]["qty_cons"] == "2"


def test_settlements_dedupe_by_ticker(tmp_path):
    s = Store(tmp_path)
    s.append_settlements([{"market_ticker": "M1", "status": "settled"}])
    s.append_settlements([{"market_ticker": "M1", "status": "voided"}])
    assert s.read_settlements()["M1"]["status"] == "settled"


def test_missed_and_runs(tmp_path):
    s = Store(tmp_path)
    s.append_missed(D, "late")
    assert s.missed_dates() == {D}
    s.append_run({"run_ts": "x", "errors": "0"})
    s.append_run({"run_ts": "y", "errors": "1"})
    assert [r["run_ts"] for r in s.read_runs()] == ["x", "y"]


def test_empty_store_reads_cleanly(tmp_path):
    s = Store(tmp_path)
    assert s.bid_dates() == [] and s.read_fills(D) == {} and s.read_settlements() == {}
    assert s.missed_dates() == set() and s.read_runs() == []

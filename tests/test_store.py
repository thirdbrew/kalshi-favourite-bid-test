from datetime import date

import pytest

from ledger.store import BID_FIELDS, FILL_FIELDS, SETTLE_FIELDS, Store, _read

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
    # Verify original rows are unchanged after failed write attempt
    assert [b["bid_id"] for b in s.read_bids(D)] == ["2026-10-26:M1", "2026-10-26:M2"]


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


def test_zero_byte_file_gets_a_header(tmp_path):
    s = Store(tmp_path)
    # Create an empty fills file
    fills_path = tmp_path / "fills" / f"{D.isoformat()}.csv"
    fills_path.parent.mkdir(parents=True, exist_ok=True)
    fills_path.touch()
    # Append a row
    s.append_fills(D, [{"bid_id": "a", "qty_cons": "1"}])
    # Assert it reads correctly
    fills = s.read_fills(D)
    assert fills["a"]["qty_cons"] == "1"


def test_unterminated_last_row_is_dropped_before_append(tmp_path):
    s = Store(tmp_path)
    fills_path = tmp_path / "fills" / f"{D.isoformat()}.csv"
    fills_path.parent.mkdir(parents=True, exist_ok=True)
    # Write header, one complete row for bid 'a', and a fragment for bid 'b' with no newline
    with fills_path.open("w", encoding="utf-8") as f:
        f.write(",".join(FILL_FIELDS) + "\n")
        f.write("a,1,,,,,,,,\n")
        f.write("b,2,")  # No newline
    # Append rows for 'b' and 'c'
    fill_b = {f: "" for f in FILL_FIELDS} | {"bid_id": "b", "qty_cons": "99"}
    fill_c = {f: "" for f in FILL_FIELDS} | {"bid_id": "c", "qty_cons": "3"}
    s.append_fills(D, [fill_b, fill_c])
    # Assert correct values: 'a' unchanged, 'b' is the new value, 'c' is added
    fills = s.read_fills(D)
    assert fills["a"]["qty_cons"] == "1"
    assert fills["b"]["qty_cons"] == "99"
    assert fills["c"]["qty_cons"] == "3"


def test_in_batch_duplicates_keep_the_first(tmp_path):
    s = Store(tmp_path)
    # Append two rows for M1 in a single call
    settle1 = {f: "" for f in SETTLE_FIELDS} | {"market_ticker": "M1", "status": "settled"}
    settle2 = {f: "" for f in SETTLE_FIELDS} | {"market_ticker": "M1", "status": "voided"}
    s.append_settlements([settle1, settle2])
    settlements = s.read_settlements()
    assert settlements["M1"]["status"] == "settled"
    # Verify only one M1 row was written
    rows = _read(tmp_path / "settlements.csv")
    m1_rows = [r for r in rows if r["market_ticker"] == "M1"]
    assert len(m1_rows) == 1


def test_read_keeps_the_first_row(tmp_path):
    s = Store(tmp_path)
    settlements_path = tmp_path / "settlements.csv"
    # Hand-write a settlements file with two M1 rows
    with settlements_path.open("w", encoding="utf-8") as f:
        f.write("market_ticker,status,result,yes_value,settled_ts\n")
        f.write("M1,settled,yes,1.0,2026-10-26T12:00:00\n")
        f.write("M1,voided,,0.5,2026-10-26T13:00:00\n")
    # Read should return the first one
    settlements = s.read_settlements()
    assert settlements["M1"]["status"] == "settled"


def test_reads_never_modify_files(tmp_path):
    s = Store(tmp_path)

    # Test 1: fills file with complete row + fragment (no trailing newline)
    fills_path = tmp_path / "fills" / f"{D.isoformat()}.csv"
    fills_path.parent.mkdir(parents=True, exist_ok=True)
    original_bytes = b"bid_id,qty_cons,qty_front,first_fill_ts_cons,first_fill_ts_front,maker_coef_cons,maker_coef_front,n_window_trades,tape_source,replay_ts\na,1,,,,,,,,\nb,2,"
    with fills_path.open("wb") as f:
        f.write(original_bytes)

    # Read fills - should return only complete row, not modify file
    fills = s.read_fills(D)
    assert len(fills) == 1 and "a" in fills

    # Verify file bytes are unchanged
    with fills_path.open("rb") as f:
        assert f.read() == original_bytes

    # Test 2: bids file with complete row + fragment (no trailing newline)
    bids_path = tmp_path / "bids" / f"{D.isoformat()}.csv"
    bids_path.parent.mkdir(parents=True, exist_ok=True)
    bids_bytes = b"bid_id,period,scan_ts,event_ticker,series_ticker,category,market_ticker,close_ts,expires_ts,side,price,fav_best_ask,size\n2026-10-26:M1,,,,,,,,,,,,\nFRAGMENT"
    with bids_path.open("wb") as f:
        f.write(bids_bytes)

    # Read bids - should return complete row, not modify file
    bids = s.read_bids(D)
    assert len(bids) == 1

    # Verify file bytes are unchanged
    with bids_path.open("rb") as f:
        assert f.read() == bids_bytes


def test_append_repairs_fragment_without_prior_read(tmp_path):
    s = Store(tmp_path)

    # Write missed.csv with header + one row + fragment with no newline
    missed_path = tmp_path / "missed.csv"
    missed_path.write_bytes(
        b"scan_date,reason\n2026-10-26,late\nINCOMPL"
    )

    # Append a new missed date - should repair fragment and add new row
    s.append_missed(date(2026, 10, 27), "late")

    # Verify missed_dates() returns both complete dates (no ValueError)
    missed = s.missed_dates()
    assert missed == {date(2026, 10, 26), date(2026, 10, 27)}

    # Verify file ends with "\n" and contains no fragment
    with missed_path.open("rb") as f:
        content = f.read()
    assert content.endswith(b"\n")
    assert b"FRAGMENT" not in content  # Incomplete line should be gone

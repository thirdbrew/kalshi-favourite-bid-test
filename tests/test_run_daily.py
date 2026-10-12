from datetime import date, datetime, timedelta, timezone

from ledger import run_daily
from ledger.clock import iso
from ledger.store import Store, _read
from tests.fakes import FakeClient, event, market


def utc(*a):
    return datetime(*a, tzinfo=timezone.utc)


def routes(now, events_ok=True):
    events = {"events": [event("EV1", "KXS", "Financials",
                               [market("EV1-A", 0.70, 0.72, iso(now + timedelta(days=2)))])]}
    return {
        "/events": events if events_ok else RuntimeError("events down"),
        "/historical/cutoff": {"trades_created_ts": "2026-08-05T00:00:00Z"},
        "/series/fee_changes": {"series_fee_change_arr": []},
        "/events/fee_changes": {"event_fee_changes": []},
        "/series": {"series": []},
        "/markets/trades": {"trades": []},
    }


def test_scans_inside_the_window_and_logs_the_run(tmp_path):
    now = utc(2026, 10, 26, 14, 1)
    assert run_daily.main(now, tmp_path, FakeClient(routes(now))) == 0
    store = Store(tmp_path)
    assert store.has_bids(date(2026, 10, 26))
    run = store.read_runs()[-1]
    assert (run["scanned"], run["period"], run["errors"]) == ("1", "p1", "0")


def test_second_run_same_day_does_not_rescan(tmp_path):
    now = utc(2026, 10, 26, 14, 1)
    run_daily.main(now, tmp_path, FakeClient(routes(now)))
    later = utc(2026, 10, 26, 15, 1)
    client = FakeClient(routes(later))
    assert run_daily.main(later, tmp_path, client) == 0
    assert "/events" not in [c[0] for c in client.calls]


def test_outside_the_window_no_scan(tmp_path):
    now = utc(2026, 11, 2, 14, 0)  # 09:00 EST
    client = FakeClient(routes(now))
    run_daily.main(now, tmp_path, client)
    assert "/events" not in [c[0] for c in client.calls]


def test_missed_days_recorded_after_noon_and_for_earlier_days(tmp_path):
    now = utc(2026, 10, 21, 16, 30)  # 12:30 ET on day 3 of the trial week, nothing ever scanned
    run_daily.main(now, tmp_path, FakeClient(routes(now)))
    assert Store(tmp_path).missed_dates() == {date(2026, 10, 19), date(2026, 10, 20), date(2026, 10, 21)}


def test_dev_days_are_never_marked_missed(tmp_path):
    now = utc(2026, 10, 12, 18, 0)
    run_daily.main(now, tmp_path, FakeClient(routes(now)))
    assert Store(tmp_path).missed_dates() == set()


def test_failed_scan_exits_1_but_later_steps_still_run(tmp_path):
    now = utc(2026, 10, 26, 14, 1)
    client = FakeClient(routes(now, events_ok=False))
    assert run_daily.main(now, tmp_path, client) == 1
    paths = [c[0] for c in client.calls]
    assert "/historical/cutoff" in paths
    assert Store(tmp_path).read_runs()[-1]["errors"] == "1"


def test_no_scans_after_the_last_period(tmp_path):
    now = utc(2027, 2, 26, 15, 1)
    client = FakeClient(routes(now))
    run_daily.main(now, tmp_path, client)
    assert "/events" not in [c[0] for c in client.calls]


def test_skipped_malformed_markets_reach_the_run_log(tmp_path):
    now = utc(2026, 10, 26, 14, 1)
    # Create routes with one good market and one market missing close_time
    good_market = market("EV1-A", 0.70, 0.72, iso(now + timedelta(days=2)))
    bad_market = {"ticker": "EV1-B", "status": "active",
                  "yes_bid_dollars": "0.5000", "yes_ask_dollars": "0.5100"}
    events = {"events": [event("EV1", "KXS", "Financials", [good_market, bad_market])]}
    test_routes = {
        "/events": events,
        "/historical/cutoff": {"trades_created_ts": "2026-08-05T00:00:00Z"},
        "/series/fee_changes": {"series_fee_change_arr": []},
        "/events/fee_changes": {"event_fee_changes": []},
        "/series": {"series": []},
        "/markets/trades": {"trades": []},
    }
    client = FakeClient(test_routes)
    assert run_daily.main(now, tmp_path, client) == 1
    store = Store(tmp_path)
    assert store.has_bids(date(2026, 10, 26))
    run = store.read_runs()[-1]
    assert run["errors"] == "1"
    assert run["scanned"] == "1"


def test_bad_missed_file_does_not_stop_replay_or_settle(tmp_path):
    now = utc(2026, 10, 26, 14, 1)
    # Pre-write a malformed missed.csv
    missed_path = tmp_path / "missed.csv"
    missed_path.write_text("scan_date,reason\nnot-a-date,x\n")
    client = FakeClient(routes(now))
    assert run_daily.main(now, tmp_path, client) == 1
    # Verify replay ran (historical/cutoff was requested)
    assert "/historical/cutoff" in [c[0] for c in client.calls]
    # Verify error was logged
    run = Store(tmp_path).read_runs()[-1]
    assert int(run["errors"]) >= 1


def test_failed_scan_is_not_marked_missed_before_noon(tmp_path):
    now = utc(2026, 10, 26, 14, 1)
    client = FakeClient(routes(now, events_ok=False))
    run_daily.main(now, tmp_path, client)
    # Today should not be marked missed even though scan failed (still inside window)
    assert date(2026, 10, 26) not in Store(tmp_path).missed_dates()


def test_15_utc_scans_after_dst_ends(tmp_path):
    now = utc(2026, 11, 2, 15, 1)  # 10:01 EST, a p1 date
    assert run_daily.main(now, tmp_path, FakeClient(routes(now))) == 0
    assert Store(tmp_path).has_bids(date(2026, 11, 2))


def test_missed_day_reason_names_the_bid_file_not_the_start_time(tmp_path):
    now = utc(2026, 10, 19, 16, 30)  # 12:30 ET on the first tracked date, no bid file
    run_daily.main(now, tmp_path, FakeClient(routes(now)))
    rows = _read(tmp_path / "missed.csv")
    assert [r["reason"] for r in rows] == [
        "no bid file by 12:00 ET (scan not run or failed; see runs.csv and the Actions log)"]

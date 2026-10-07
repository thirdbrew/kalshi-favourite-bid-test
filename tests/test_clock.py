from datetime import date, datetime, timezone

import pytest

from ledger.clock import iso, parse_ts, past_scan_window, period_dates, period_for, scan_allowed, scan_date


def utc(*a):
    return datetime(*a, tzinfo=timezone.utc)


def test_14_utc_is_10_et_before_dst_ends():
    assert scan_allowed(utc(2026, 10, 20, 14, 0))


def test_after_dst_ends_15_utc_is_10_et_and_14_utc_is_too_early():
    assert scan_allowed(utc(2026, 11, 2, 15, 0))
    assert not scan_allowed(utc(2026, 11, 2, 14, 0))


def test_window_is_0955_inclusive_to_1200_exclusive():
    assert scan_allowed(utc(2026, 10, 20, 13, 55))      # 09:55 ET
    assert not scan_allowed(utc(2026, 10, 20, 13, 54))  # 09:54 ET
    assert not scan_allowed(utc(2026, 10, 20, 16, 0))   # 12:00 ET
    assert past_scan_window(utc(2026, 10, 20, 16, 1))   # 12:01 ET is a missed day if no scan


def test_scan_date_is_the_eastern_date():
    assert scan_date(utc(2026, 10, 21, 2, 0)) == date(2026, 10, 20)  # 22:00 ET the day before


@pytest.mark.parametrize("d,label", [
    (date(2026, 10, 18), "dev"), (date(2026, 10, 19), "trial"), (date(2026, 10, 25), "trial"),
    (date(2026, 10, 26), "p1"), (date(2026, 12, 2), "p1"), (date(2026, 12, 3), "buffer"),
    (date(2027, 1, 3), "buffer"), (date(2027, 1, 4), "p2"), (date(2027, 2, 24), "p2"),
    (date(2027, 2, 25), None),
])
def test_period_for(d, label):
    assert period_for(d) == label


def test_period_dates():
    assert period_dates("p1") == (date(2026, 10, 26), date(2026, 12, 2))


@pytest.mark.parametrize("s", ["2026-10-04T17:03:23.86327Z", "2026-10-04T17:03:23Z",
                               "2026-10-04T13:03:23-04:00"])
def test_parse_ts_handles_kalshi_formats(s):
    assert parse_ts(s).replace(microsecond=0) == utc(2026, 10, 4, 17, 3, 23)


def test_iso_round_trips():
    t = utc(2026, 10, 20, 14, 0, 5)
    assert iso(t) == "2026-10-20T14:00:05Z"
    assert parse_ts(iso(t)) == t

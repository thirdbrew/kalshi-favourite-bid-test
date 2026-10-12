"""Entry point for .github/workflows/daily.yml.

Order: scan (only inside 09:55-12:00 ET, once per date) -> record missed days -> replay expired
bids -> record settlements -> append the run log. Every step runs even if an earlier one failed.
Exits 1 if any step reported an error, after writing what it could, so GitHub emails the owner.
"""
import sys
import traceback
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from ledger import config, replay, scan, settle
from ledger.clock import iso, past_scan_window, period_for, scan_allowed, scan_date
from ledger.fees import FeeSchedule
from ledger.kalshi import KalshiClient
from ledger.store import Store

MISSED_REASON = "no bid file by 12:00 ET (scan not run or failed; see runs.csv and the Actions log)"


def days_to_mark_missed(store, now_utc: datetime) -> list[date]:
    today = scan_date(now_utc)
    have, missed = set(store.bid_dates()), store.missed_dates()
    out, d = [], config.FIRST_TRACKED_DATE
    while d <= min(today, config.LAST_SCAN_DATE):
        if d not in have and d not in missed and (d < today or past_scan_window(now_utc)):
            out.append(d)
        d += timedelta(days=1)
    return out


def main(now_utc: datetime | None = None, root=Path("data"), client=None) -> int:
    now_utc = now_utc or datetime.now(timezone.utc)
    client = client or KalshiClient()
    store = Store(root)
    errors: list[str] = []
    today = scan_date(now_utc)
    period = period_for(today)
    counts = {"scanned": 0, "replayed": 0, "settled": 0, "missed_recorded": 0}

    try:
        if (period is not None and scan_allowed(now_utc) and not store.has_bids(today)
                and today not in store.missed_dates()):
            counts["scanned"] = scan.run(client, store, now_utc, period, errors)
    except Exception as e:  # noqa: BLE001 - every failure must reach the run log
        errors.append(f"scan: {e!r}")
        print(traceback.format_exc(), file=sys.stderr)

    try:
        for d in days_to_mark_missed(store, now_utc):
            store.append_missed(d, MISSED_REASON)
            counts["missed_recorded"] += 1
    except Exception as e:  # noqa: BLE001
        errors.append(f"missed: {e!r}")
        print(traceback.format_exc(), file=sys.stderr)

    try:
        fees = FeeSchedule.from_api(client)
        counts["replayed"] = replay.run(client, store, fees, now_utc, errors)
    except Exception as e:  # noqa: BLE001
        errors.append(f"replay: {e!r}")
        print(traceback.format_exc(), file=sys.stderr)

    try:
        counts["settled"] = settle.run(client, store, now_utc, errors)
    except Exception as e:  # noqa: BLE001
        errors.append(f"settle: {e!r}")
        print(traceback.format_exc(), file=sys.stderr)

    try:
        store.append_run({"run_ts": iso(now_utc), "scan_date": today.isoformat(), "period": period or "",
                          **{k: str(v) for k, v in counts.items()},
                          "requests": str(getattr(client, "requests_made", 0)),
                          "retries": str(getattr(client, "retries", 0)), "errors": str(len(errors))})
    except Exception as e:  # noqa: BLE001
        print(f"run log: {e!r}", file=sys.stderr)
        print(traceback.format_exc(), file=sys.stderr)
        return 1

    print(f"{iso(now_utc)} {counts} errors={len(errors)}")
    for e in errors:
        print(e, file=sys.stderr)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())

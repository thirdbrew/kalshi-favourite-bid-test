"""Record the result of every market that got a fill under either rule.

Daily runs check markets whose stored close time has passed, plus a seventh of the rest each day
(rotated by ticker hash), because markets that can close early may settle before their listed
close. `python -m ledger.settle --all` checks every pending market; run it before each readout.
"""
import argparse
import sys
import zlib
from datetime import datetime, timezone
from pathlib import Path

from ledger.clock import parse_ts, to_et
from ledger.kalshi import KalshiClient, KalshiError, NotFound, is_transient
from ledger.store import Store

SETTLED_RESULTS = ("yes", "no", "scalar")


def fetch_market(client, ticker: str) -> dict:
    try:
        return client.get(f"/markets/{ticker}")["market"]
    except NotFound:
        return client.get(f"/historical/markets/{ticker}")["market"]


def settlement_row(market: dict) -> dict | None:
    """A row once the market is finalized with a settlement time; None while still pending."""
    if market.get("status") != "finalized" or not market.get("settlement_ts"):
        return None
    result = market.get("result") or ""
    if result in SETTLED_RESULTS:
        return {"market_ticker": market["ticker"], "status": "settled", "result": result,
                "yes_value": f"{float(market['settlement_value_dollars']):.4f}",
                "settled_ts": market["settlement_ts"]}
    return {"market_ticker": market["ticker"], "status": "voided", "result": result,
            "yes_value": "", "settled_ts": market["settlement_ts"]}


def pending_markets(store) -> dict[str, datetime]:
    """{ticker: latest stored close time} for filled markets with no settlement row yet."""
    settled = store.read_settlements()
    pending = {}
    for d in store.bid_dates():
        fills = store.read_fills(d)
        for bid in store.read_bids(d):
            f = fills.get(bid["bid_id"])
            if f and float(f["qty_front"]) > 0 and bid["market_ticker"] not in settled:
                close = parse_ts(bid["close_ts"])
                prev = pending.get(bid["market_ticker"])
                pending[bid["market_ticker"]] = close if prev is None else max(prev, close)
    return pending


def due_today(ticker: str, close_ts: datetime, now_utc: datetime) -> bool:
    return close_ts <= now_utc or zlib.crc32(ticker.encode()) % 7 == to_et(now_utc).weekday()


def run(client, store, now_utc: datetime, errors: list, full: bool = False, max_consecutive_failures: int = 5) -> int:
    rows = []
    consecutive_failures = 0
    for ticker, close_ts in sorted(pending_markets(store).items()):
        if not full and not due_today(ticker, close_ts, now_utc):
            continue
        try:
            row = settlement_row(fetch_market(client, ticker))
        except (KalshiError, KeyError, ValueError, TypeError) as e:
            errors.append(f"settle {ticker}: {e!r}")
            if not is_transient(e):
                continue  # deterministic: skip, neither counted nor a reset
            consecutive_failures += 1
            if consecutive_failures >= max_consecutive_failures:
                errors.append(f"settle: aborted after {consecutive_failures} consecutive failures; remaining markets retried next run")
                store.append_settlements(rows)
                return len(rows)
            continue
        consecutive_failures = 0
        if row is not None:
            rows.append(row)
    store.append_settlements(rows)
    return len(rows)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Record settlements for filled paper bids.")
    ap.add_argument("--all", action="store_true", help="check every pending market, not today's share")
    ap.add_argument("--data", default="data")
    a = ap.parse_args(argv)
    errors = []
    n = run(KalshiClient(), Store(Path(a.data)), datetime.now(timezone.utc), errors, full=a.all)
    print(f"settled {n} markets, {len(errors)} errors")
    for e in errors:
        print(e, file=sys.stderr)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())

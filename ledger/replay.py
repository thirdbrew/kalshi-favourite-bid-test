"""Apply R4 to every bid whose life has ended and that has no fills row yet."""
from datetime import datetime

from ledger.clock import iso, parse_ts
from ledger.fills import FillResult, parse_trade, replay_bid
from ledger.kalshi import KalshiError, is_transient


def fetch_trades(client, ticker: str, start: datetime, end: datetime, cutoff: datetime):
    """All trades for `ticker` in [start, end). The part before Kalshi's live-data cutoff is
    served by /historical/trades. Returns (trades, source)."""
    raw = []
    if start < cutoff:
        raw += client.paged("/historical/trades", {
            "ticker": ticker, "min_ts": int(start.timestamp()),
            "max_ts": int(min(end, cutoff).timestamp()) + 1, "limit": 1000}, "trades")
    if end > cutoff:
        raw += client.paged("/markets/trades", {
            "ticker": ticker, "min_ts": int(max(start, cutoff).timestamp()),
            "max_ts": int(end.timestamp()) + 1, "limit": 1000}, "trades")
    source = "live" if start >= cutoff else ("historical" if end <= cutoff else "mixed")
    unique = {d["trade_id"]: d for d in raw}
    return [parse_trade(d) for d in unique.values()], source


def fill_row(bid: dict, r: FillResult, fees, source: str, now_utc: datetime) -> dict:
    def coef(ts):
        if ts is None:
            return ""
        return f"{fees.maker_coef(bid['series_ticker'], bid['event_ticker'], ts):.6f}"

    return {
        "bid_id": bid["bid_id"],
        "qty_cons": f"{r.qty_cons:g}",
        "qty_front": f"{r.qty_front:g}",
        "first_fill_ts_cons": iso(r.first_fill_ts_cons) if r.first_fill_ts_cons else "",
        "first_fill_ts_front": iso(r.first_fill_ts_front) if r.first_fill_ts_front else "",
        "maker_coef_cons": coef(r.first_fill_ts_cons),
        "maker_coef_front": coef(r.first_fill_ts_front),
        "n_window_trades": str(r.n_window_trades),
        "tape_source": source,
        "replay_ts": iso(now_utc),
    }


def run(client, store, fees, now_utc: datetime, errors: list, max_bids: int = 6000,
        max_consecutive_failures: int = 5, flush_every: int = 100) -> int:
    cutoff = parse_ts(client.get("/historical/cutoff")["trades_created_ts"])
    done = 0
    consecutive_failures = 0

    for d in store.bid_dates():
        have = store.read_fills(d)
        due = [b for b in store.read_bids(d)
               if b["bid_id"] not in have and parse_ts(b["expires_ts"]) <= now_utc]
        rows = []

        for bid in due:
            if done + len(rows) >= max_bids:
                break

            start, end = parse_ts(bid["scan_ts"]), parse_ts(bid["expires_ts"])
            try:
                trades, source = fetch_trades(client, bid["market_ticker"], start, end, cutoff)
                result = replay_bid(bid["side"], float(bid["price"]), float(bid["size"]), start, end, trades)
                rows.append(fill_row(bid, result, fees, source, now_utc))
                consecutive_failures = 0
            except (KalshiError, KeyError, ValueError, TypeError) as e:
                errors.append(f"replay {bid['bid_id']}: {e!r}")
                if not is_transient(e):
                    continue  # deterministic: skip, neither counted nor a reset
                consecutive_failures += 1
                if consecutive_failures >= max_consecutive_failures:
                    errors.append(f"replay: aborted after {consecutive_failures} consecutive failures; remaining bids retried next run")
                    store.append_fills(d, rows)
                    return done + len(rows)
                continue

            # Flush in chunks every flush_every rows
            if len(rows) >= flush_every:
                store.append_fills(d, rows)
                done += len(rows)
                rows = []

        # Flush remaining rows at end of date
        store.append_fills(d, rows)
        done += len(rows)
        if done >= max_bids:
            break

    return done

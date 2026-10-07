"""R1-R3: one scan -> one bid file for the scan's ET date."""
from datetime import datetime

from ledger import config
from ledger.clock import iso, scan_date
from ledger.sampling import sample_markets
from ledger.universe import Candidate, eligible


def collect_candidates(client, now_utc: datetime, skipped=None) -> list[Candidate]:
    events = client.paged("/events", {"status": "open", "with_nested_markets": "true", "limit": 200}, "events")
    out = []
    seen_tickers = set()

    for event in events:
        try:
            markets = event.get("markets") or []
            if not hasattr(markets, '__iter__') or isinstance(markets, (str, bytes)):
                # markets is not iterable (or is a string/bytes)
                if skipped is not None:
                    event_ticker = event.get("event_ticker", "?") if isinstance(event, dict) else "?"
                    skipped.append((event_ticker, repr(TypeError("markets is not iterable"))))
                continue
        except (KeyError, ValueError, TypeError, AttributeError) as e:
            if skipped is not None:
                event_ticker = event.get("event_ticker", "?") if isinstance(event, dict) else "?"
                skipped.append((event_ticker, repr(e)))
            continue

        for market in markets:
            try:
                c = eligible(event, market, now_utc)
                if c is not None:
                    # De-duplicate by market_ticker, keep first
                    if c.market_ticker not in seen_tickers:
                        out.append(c)
                        seen_tickers.add(c.market_ticker)
            except (KeyError, ValueError, TypeError, AttributeError) as e:
                if skipped is not None:
                    ticker = "?"
                    if isinstance(market, dict):
                        ticker = market.get("ticker", "?")
                    skipped.append((ticker, repr(e)))
                continue

    return out


def bid_row(c: Candidate, now_utc: datetime, period: str) -> dict:
    d = scan_date(now_utc)
    return {
        "bid_id": f"{d.isoformat()}:{c.market_ticker}",
        "period": period,
        "scan_ts": iso(now_utc),
        "event_ticker": c.event_ticker,
        "series_ticker": c.series_ticker,
        "category": c.category,
        "market_ticker": c.market_ticker,
        "close_ts": iso(c.close_ts),
        "expires_ts": iso(min(now_utc + config.BID_LIFE, c.close_ts)),
        "side": c.side,
        "price": f"{c.price:.4f}",
        "fav_best_ask": f"{c.fav_best_ask:.4f}",
        "size": f"{config.BID_SIZE:g}",
    }


def run(client, store, now_utc: datetime, period: str, errors=None) -> int:
    skipped = []
    candidates = collect_candidates(client, now_utc, skipped=skipped)
    chosen = sample_markets(candidates, scan_date(now_utc))
    rows = [bid_row(c, now_utc, period) for c in chosen]

    if not rows:
        raise RuntimeError("scan found no eligible markets")

    if skipped and errors is not None and isinstance(errors, list):
        errors.append(f"scan: skipped {len(skipped)} malformed market(s); first: {skipped[0][0]} {skipped[0][1]}")

    store.write_bids(scan_date(now_utc), rows)
    return len(rows)

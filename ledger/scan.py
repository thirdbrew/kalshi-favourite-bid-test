"""R1-R3: one scan -> one bid file for the scan's ET date."""
from datetime import datetime

from ledger import config
from ledger.clock import iso, scan_date
from ledger.sampling import sample_markets
from ledger.universe import Candidate, eligible


def collect_candidates(client, now_utc: datetime) -> list[Candidate]:
    events = client.paged("/events", {"status": "open", "with_nested_markets": "true", "limit": 200}, "events")
    out = []
    for event in events:
        for market in event.get("markets") or []:
            c = eligible(event, market, now_utc)
            if c is not None:
                out.append(c)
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


def run(client, store, now_utc: datetime, period: str) -> int:
    chosen = sample_markets(collect_candidates(client, now_utc), scan_date(now_utc))
    rows = [bid_row(c, now_utc, period) for c in chosen]
    store.write_bids(scan_date(now_utc), rows)
    return len(rows)

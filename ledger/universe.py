"""R1: which markets are eligible at scan time, and which side is the favourite."""
from dataclasses import dataclass
from datetime import datetime

from ledger import config
from ledger.clock import parse_ts


@dataclass(frozen=True)
class Candidate:
    event_ticker: str
    series_ticker: str
    category: str
    market_ticker: str
    close_ts: datetime
    side: str            # "yes" or "no": the favourite
    price: float         # the favourite's best bid, dollars
    fav_best_ask: float  # the favourite's best ask, dollars


def parse_dollars(value) -> float | None:
    if value in (None, ""):
        return None
    return round(float(value), 4)


def favourite(yes_bid: float | None, yes_ask: float | None) -> tuple[str, float, float] | None:
    """(side, best bid, best ask) of the favourite, or None if the market fails R1's book tests.
    NO best bid = 1 - YES best ask; NO best ask = 1 - YES best bid.
    A crossed or locked book (YES bid >= YES ask) is excluded (C3): a bid at or above the ask is
    not a resting maker order."""
    if yes_bid is None or yes_ask is None:
        return None
    if yes_bid >= yes_ask:
        return None
    if yes_bid < config.MIN_TWO_SIDED_BID or yes_ask > config.MAX_TWO_SIDED_ASK:
        return None
    no_bid = round(1 - yes_ask, 4)
    no_ask = round(1 - yes_bid, 4)
    if yes_bid > no_bid:
        side, bid, ask = "yes", yes_bid, yes_ask
    elif no_bid > yes_bid:
        side, bid, ask = "no", no_bid, no_ask
    else:
        return None
    if not (config.FAV_MIN_BID <= bid <= config.FAV_MAX_BID):
        return None
    return side, bid, ask


def is_combo(event: dict, market: dict) -> bool:
    tickers = (event.get("series_ticker") or "", event.get("event_ticker") or "", market.get("ticker") or "")
    return any(t.startswith(config.COMBO_PREFIX) for t in tickers) or bool(market.get("mve_collection_ticker"))


def eligible(event: dict, market: dict, now_utc: datetime) -> Candidate | None:
    category = event.get("category") or ""
    if not category or category in config.EXCLUDED_CATEGORIES:
        return None
    if is_combo(event, market):
        return None
    if market.get("status") != "active":
        return None
    close = parse_ts(market["close_time"])
    if not (config.MIN_TIME_TO_CLOSE <= close - now_utc <= config.MAX_TIME_TO_CLOSE):
        return None
    fav = favourite(parse_dollars(market.get("yes_bid_dollars")), parse_dollars(market.get("yes_ask_dollars")))
    if fav is None:
        return None
    side, bid, ask = fav
    return Candidate(event["event_ticker"], event.get("series_ticker") or "", category,
                     market["ticker"], close, side, bid, ask)

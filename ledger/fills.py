"""R4: replay one paper bid against the public trade record.

Kalshi reports each trade's direction as taker_outcome_side: the outcome the taker became long
(docs.kalshi.com/getting_started/order_direction). A resting YES bid is long YES, so only a taker
going long NO can hit it, at the trade's YES price. A resting NO bid is hit only by a taker going
long YES, at the trade's NO price.
"""
from dataclasses import dataclass
from datetime import datetime

from ledger.clock import parse_ts


@dataclass(frozen=True)
class Trade:
    ts: datetime
    yes_price: float
    no_price: float
    count: float
    taker_outcome_side: str
    is_block: bool


def parse_trade(d: dict) -> Trade:
    return Trade(
        ts=parse_ts(d["created_time"]),
        yes_price=round(float(d["yes_price_dollars"]), 4),
        no_price=round(float(d["no_price_dollars"]), 4),
        count=float(d["count_fp"]),
        taker_outcome_side=d["taker_outcome_side"],
        is_block=bool(d.get("is_block_trade")),
    )


@dataclass(frozen=True)
class FillResult:
    qty_cons: float
    qty_front: float
    first_fill_ts_cons: datetime | None
    first_fill_ts_front: datetime | None
    n_window_trades: int


def replay_bid(side: str, price: float, size: float, start: datetime, end: datetime,
               trades: list[Trade]) -> FillResult:
    """Conservative: only trades strictly through the bid count (the level was swept, so that
    volume would have reached this order first), capped at `size`.
    Front-of-queue: trades at or through the bid count, capped at `size`.
    Block trades and trades outside [start, end) are ignored.
    `price` is rounded to 4 dp, the precision of stored prices and parsed trades, so float noise
    such as 1 - 0.07 = 0.9299999999999999 cannot move the at-bid line."""
    if side not in ("yes", "no"):
        raise ValueError(f"side must be 'yes' or 'no', got {side!r}")
    price = round(price, 4)
    hitting = "no" if side == "yes" else "yes"
    cons = front = 0.0
    first_cons = first_front = None
    n = 0
    for t in sorted(trades, key=lambda t: t.ts):
        if t.is_block or not (start <= t.ts < end):
            continue
        n += 1
        if t.taker_outcome_side != hitting:
            continue
        p = t.yes_price if side == "yes" else t.no_price
        if p <= price and front < size:
            front = min(size, front + t.count)
            first_front = first_front or t.ts
        if p < price and cons < size:
            cons = min(size, cons + t.count)
            first_cons = first_cons or t.ts
    return FillResult(round(cons, 2), round(front, 2), first_cons, first_front, n)

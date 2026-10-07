"""R2: up to MARKETS_PER_EVENT markets per event, chosen by an RNG seeded from the date and event.

Reproduction recipe (to verify or reimplement):
1. Seed derivation: seed = first 8 bytes of sha256(f"{scan_date.isoformat()}|{event_ticker}"),
   encoded as UTF-8, read as a big-endian unsigned integer.
2. Date: scan_date is the Eastern-time calendar date of the scan (a `date` object, not `datetime`).
3. Per-event RNG: create one `random.Random(seed)` instance per event using the seed derived above.
4. Market pool: for each event, collect eligible markets, sort ascending by market_ticker.
5. Sample: from the sorted pool, draw `min(k, len(pool))` markets via `rng.sample()`.
   For the default k=2, this yields up to 2 markets per event; events with fewer than k markets
   are returned in full.
6. Output order: events are processed in ascending event-ticker order; within each event,
   output is in draw order (the order returned by `rng.sample()`).
"""
import hashlib
import random
from collections import defaultdict
from datetime import date

from ledger import config
from ledger.universe import Candidate


def event_seed(scan_date: date, event_ticker: str) -> int:
    digest = hashlib.sha256(f"{scan_date.isoformat()}|{event_ticker}".encode()).digest()
    return int.from_bytes(digest[:8], "big")


def sample_markets(candidates: list[Candidate], scan_date: date,
                   k: int = config.MARKETS_PER_EVENT) -> list[Candidate]:
    by_event = defaultdict(list)
    for c in candidates:
        by_event[c.event_ticker].append(c)
    chosen = []
    for event_ticker in sorted(by_event):
        pool = sorted(by_event[event_ticker], key=lambda c: c.market_ticker)
        rng = random.Random(event_seed(scan_date, event_ticker))
        chosen.extend(rng.sample(pool, min(k, len(pool))))
    return chosen

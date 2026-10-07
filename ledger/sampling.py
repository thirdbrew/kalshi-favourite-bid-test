"""R2: up to MARKETS_PER_EVENT markets per event, chosen by an RNG seeded from the date and event."""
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

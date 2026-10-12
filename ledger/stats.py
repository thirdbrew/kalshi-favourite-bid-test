"""R7-R9: contract-weighted mean, event-clustered bootstrap, verdict, Benjamini-Hochberg."""
import math
import random
from dataclasses import dataclass

from ledger import config


@dataclass(frozen=True)
class EventTotal:
    event_ticker: str
    pnl: float  # dollars, summed over the event's fills
    qty: float  # contracts filled in the event


def mean_cents(events: list[EventTotal]) -> float:
    qty = sum(e.qty for e in events)
    return float("nan") if qty == 0 else 100 * sum(e.pnl for e in events) / qty


def bootstrap_means(events: list[EventTotal], n_boot: int | None = None,
                    seed: int | None = None) -> list[float]:
    """Sorted contract-weighted means of `n_boot` resamples of whole events, with replacement.
    Defaults are read from config at call time, so the registered values are always the ones used."""
    n_boot = config.N_BOOT if n_boot is None else n_boot
    rng = random.Random(config.BOOT_SEED if seed is None else seed)
    events = sorted(events, key=lambda e: e.event_ticker)
    n = len(events)
    means = []
    for _ in range(n_boot):
        pnl = qty = 0.0
        for _ in range(n):
            e = events[rng.randrange(n)]
            pnl += e.pnl
            qty += e.qty
        means.append(100 * pnl / qty if qty else float("nan"))
    return sorted(means)


def percentile_ci(sorted_means: list[float], alpha: float = 0.05) -> tuple[float, float]:
    b = len(sorted_means)
    return sorted_means[math.floor(alpha / 2 * b)], sorted_means[math.ceil((1 - alpha / 2) * b) - 1]


def drop_top(events: list[EventTotal], k: int | None = None) -> list[EventTotal]:
    """Remove the k events with the largest absolute total P&L (k defaults to config at call time)."""
    k = config.DROP_TOP_EVENTS if k is None else k
    return sorted(events, key=lambda e: (-abs(e.pnl), e.event_ticker))[k:]


def bootstrap_p(sorted_means: list[float]) -> float:
    """Two-sided bootstrap p-value against a mean of 0."""
    if any(math.isnan(m) for m in sorted_means):
        return float("nan")
    b = len(sorted_means)
    below = sum(1 for m in sorted_means if m <= 0) / b
    above = sum(1 for m in sorted_means if m >= 0) / b
    return min(1.0, 2 * min(below, above))


def bh_reject(pvals: list[float], q: float | None = None) -> list[bool]:
    """Benjamini-Hochberg step-up: True where the hypothesis is rejected at FDR q."""
    q = config.BH_Q if q is None else q
    m = len(pvals)
    order = sorted(range(m), key=lambda i: pvals[i])
    k_max = 0
    for rank, i in enumerate(order, start=1):
        if pvals[i] <= rank / m * q:
            k_max = rank
    rejected = set(order[:k_max])
    return [i in rejected for i in range(m)]


def decide(n_events: int, lo: float, hi: float, front_mean: float, drop_top_mean: float) -> str:
    """R8, evaluated in order."""
    if n_events < config.MIN_EVENTS:
        return "INCONCLUSIVE"
    if lo > 0 and front_mean > 0 and drop_top_mean > 0:
        return "PASS"
    if (hi - lo) / 2 > config.MAX_HALF_WIDTH_CENTS:
        return "INCONCLUSIVE"
    return "FAIL"

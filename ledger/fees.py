"""Kalshi fee state at a point in time (R5).

Per-contract fee = coef * p * (1 - p). The taker coef is 0.07 * M. The maker coef is
0.0175 * M on 'quadratic_with_maker_fees', 0.035 * M on 'quadratic_with_combo_maker_fees',
and 0 otherwise. Direct members are charged per fill, rounded UP to $0.0001.

Precedence at time t: the latest event override scheduled at or before t, else the latest
series change scheduled at or before t, else the series' current state from GET /series,
else plain quadratic x1. Margin fee types ('margin_*') apply to margin products and are ignored.
A row whose fee type or multiplier is missing, None or non-numeric is skipped, not raised on, and
counted in FeeSchedule.skipped_rows. (A /series row with a fee type but no multiplier keeps its
documented default multiplier of 1.)
"""
import math
from dataclasses import dataclass
from datetime import datetime

from ledger.clock import parse_ts


@dataclass(frozen=True)
class FeeState:
    fee_type: str
    multiplier: float


DEFAULT_STATE = FeeState("quadratic", 1.0)


def _is_margin(fee_type) -> bool:
    return isinstance(fee_type, str) and fee_type.startswith("margin")


def _fee_state(fee_type, multiplier) -> FeeState | None:
    """The FeeState for a well-formed row, or None if the type or multiplier is unusable."""
    if not isinstance(fee_type, str) or not fee_type:
        return None
    try:
        m = float(multiplier)
    except (TypeError, ValueError):
        return None
    return FeeState(fee_type, m) if math.isfinite(m) else None


def coefs(state: FeeState) -> tuple[float, float]:
    """(taker_coef, maker_coef)."""
    m = state.multiplier
    if state.fee_type == "quadratic_with_maker_fees":
        return 0.07 * m, 0.0175 * m
    if state.fee_type == "quadratic_with_combo_maker_fees":
        return 0.07 * m, 0.035 * m
    if state.fee_type == "flat":
        return 0.035 * m, 0.0
    return 0.07 * m, 0.0


def fee_per_fill(coef: float, price: float, qty: float) -> float:
    """Dollars for one fill of `qty` contracts at `price`, rounded up to $0.0001."""
    raw = coef * price * (1 - price) * qty
    return math.ceil(round(raw * 10_000, 6)) / 10_000


class FeeSchedule:
    def __init__(self, series_changes, event_changes, series_current):
        """series_changes / event_changes: {ticker: [(datetime, FeeState), ...]} in any order.
        series_current: {series_ticker: FeeState}."""
        self._series = {k: sorted(v, key=lambda x: x[0]) for k, v in series_changes.items()}
        self._event = {k: sorted(v, key=lambda x: x[0]) for k, v in event_changes.items()}
        self._current = dict(series_current)
        self.skipped_rows = 0  # malformed API rows skipped by from_api

    @classmethod
    def from_api(cls, client):
        skipped = 0
        series_changes = {}
        body = client.get("/series/fee_changes", {"show_historical": "true"})
        for a in body.get("series_fee_change_arr") or []:
            if _is_margin(a.get("fee_type")):
                continue
            st = _fee_state(a.get("fee_type"), a.get("fee_multiplier"))
            if st is None:
                skipped += 1
                continue
            series_changes.setdefault(a["series_ticker"], []).append((parse_ts(a["scheduled_ts"]), st))
        event_changes = {}
        for a in client.paged("/events/fee_changes", {"limit": 1000}, "event_fee_changes"):
            if _is_margin(a.get("fee_type_override")):
                continue
            st = _fee_state(a.get("fee_type_override"), a.get("fee_multiplier_override"))
            if st is None:
                skipped += 1
                continue
            event_changes.setdefault(a["event_ticker"], []).append((parse_ts(a["scheduled_ts"]), st))
        current = {}
        for s in client.paged("/series", {}, "series"):
            mult = s.get("fee_multiplier")
            st = _fee_state(s.get("fee_type"), 1 if mult is None else mult)
            if st is None:
                skipped += 1
                continue
            current[s["ticker"]] = st
        schedule = cls(series_changes, event_changes, current)
        schedule.skipped_rows = skipped
        return schedule

    def state(self, series_ticker: str, event_ticker: str, t: datetime) -> FeeState:
        for ts, st in reversed(self._event.get(event_ticker, [])):
            if ts <= t:
                return st
        for ts, st in reversed(self._series.get(series_ticker, [])):
            if ts <= t:
                return st
        return self._current.get(series_ticker, DEFAULT_STATE)

    def maker_coef(self, series_ticker: str, event_ticker: str, t: datetime) -> float:
        return coefs(self.state(series_ticker, event_ticker, t))[1]

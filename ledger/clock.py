"""Time helpers: Eastern-time scan window (R3), period labels (R6), Kalshi timestamp parsing."""
from datetime import date, datetime, timezone

from ledger import config


def to_et(now_utc: datetime) -> datetime:
    return now_utc.astimezone(config.ET)


def scan_date(now_utc: datetime) -> date:
    return to_et(now_utc).date()


def scan_allowed(now_utc: datetime) -> bool:
    t = to_et(now_utc).time()
    return config.SCAN_WINDOW_START <= t < config.SCAN_WINDOW_END


def past_scan_window(now_utc: datetime) -> bool:
    return to_et(now_utc).time() >= config.SCAN_WINDOW_END


def period_for(d: date) -> str | None:
    """'dev' before the trial week, the period label inside one, None after the last scan date."""
    if d < config.FIRST_TRACKED_DATE:
        return "dev"
    for label, first, last in config.PERIODS:
        if first <= d <= last:
            return label
    return None


def period_dates(label: str) -> tuple[date, date]:
    for name, first, last in config.PERIODS:
        if name == label:
            return first, last
    raise KeyError(label)


def parse_ts(s: str) -> datetime:
    """Kalshi ISO timestamps ('...Z', any fractional precision, or an explicit offset) -> aware UTC."""
    return datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone(timezone.utc)


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")

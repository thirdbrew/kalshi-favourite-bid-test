"""config.py must say exactly what PREREGISTRATION.md says. Changing a value here means a new registration."""
from datetime import date, datetime, time, timedelta

from ledger import config


def test_universe_and_bid_rules():
    assert config.EXCLUDED_CATEGORIES == {"Sports", "Politics", "Elections"}
    assert config.COMBO_PREFIX == "KXMVE"
    assert (config.MIN_TIME_TO_CLOSE, config.MAX_TIME_TO_CLOSE) == (timedelta(hours=6), timedelta(days=60))
    assert (config.MIN_TWO_SIDED_BID, config.MAX_TWO_SIDED_ASK) == (0.01, 0.99)
    assert (config.FAV_MIN_BID, config.FAV_MAX_BID) == (0.50, 0.99)
    assert (config.MARKETS_PER_EVENT, config.BID_SIZE, config.BID_LIFE) == (2, 10.0, timedelta(hours=24))
    assert (config.SCAN_WINDOW_START, config.SCAN_WINDOW_END) == (time(9, 55), time(12, 0))


def test_periods_and_freezes():
    assert config.PERIODS == (
        ("trial", date(2026, 10, 19), date(2026, 10, 25)),
        ("p1", date(2026, 10, 26), date(2026, 12, 2)),
        ("buffer", date(2026, 12, 3), date(2027, 1, 3)),
        ("p2", date(2027, 1, 4), date(2027, 2, 24)),
    )
    assert config.FREEZES["p1"] == datetime(2026, 12, 4, 6, 0, tzinfo=config.ET)
    assert config.FREEZES["p2"] == datetime(2027, 2, 26, 6, 0, tzinfo=config.ET)


def test_settlement_allowance():
    # C6: a fill counts only if its market's scheduled close is at or before freeze - 48 h.
    assert config.SETTLEMENT_ALLOWANCE == timedelta(hours=48)


def test_statistics():
    assert (config.MIN_EVENTS, config.MAX_HALF_WIDTH_CENTS, config.DROP_TOP_EVENTS) == (300, 3.0, 5)
    assert (config.N_BOOT, config.BOOT_SEED, config.BH_Q, config.MIN_CELL_EVENTS) == (2000, 20261026, 0.10, 10)


def test_price_and_time_buckets():
    assert config.PRICE_BANDS == (("50-70", 50, 70), ("71-90", 71, 90), ("91-99", 91, 99))
    assert config.TTC_BUCKETS == (("<=1d", timedelta(days=1)), ("1-7d", timedelta(days=7)), ("7-60d", timedelta(days=60)))


def test_api_endpoint():
    assert config.BASE_URL == "https://external-api.kalshi.com/trade-api/v2"

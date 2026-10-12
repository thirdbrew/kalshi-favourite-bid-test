from datetime import datetime, timedelta, timezone

import pytest

from ledger.clock import iso
from ledger.universe import eligible, favourite
from tests.fakes import event, market

NOW = datetime(2026, 10, 20, 14, 0, tzinfo=timezone.utc)
CLOSE_OK = iso(NOW + timedelta(days=3))


@pytest.mark.parametrize("yes_bid,yes_ask,expected", [
    (0.62, 0.64, ("yes", 0.62, 0.64)),
    (0.10, 0.11, ("no", 0.89, 0.90)),
    (0.45, 0.47, ("no", 0.53, 0.55)),
    (0.98, 0.99, ("yes", 0.98, 0.99)),
    (0.48, 0.52, None),   # tie: NO bid 0.48 = YES bid 0.48
    (0.40, 0.55, None),   # favourite bid 0.45 < 0.50
    (0.00, 0.05, None),   # no YES bid: one-sided
    (0.95, 1.00, None),   # no YES ask: one-sided
    (None, 0.50, None),
    (0.60, 0.55, None),   # crossed: a bid above the ask is not a resting maker order
    (0.50, 0.50, None),   # locked: bid equal to the ask
    (0.50, 0.52, ("yes", 0.50, 0.52)),   # favourite bid exactly at FAV_MIN_BID
    (0.01, 0.02, ("no", 0.98, 0.99)),    # YES bid at MIN_TWO_SIDED_BID; NO favourite at 0.98
])
def test_favourite(yes_bid, yes_ask, expected):
    assert favourite(yes_bid, yes_ask) == expected


def ok_event(category="Financials", series="KXINX", markets=None):
    return event("KXINX-26OCT20", series, category, markets or [market("KXINX-26OCT20-B1", 0.70, 0.72, CLOSE_OK)])


def test_eligible_market_becomes_candidate():
    e = ok_event()
    c = eligible(e, e["markets"][0], NOW)
    assert (c.event_ticker, c.series_ticker, c.category, c.market_ticker) == (
        "KXINX-26OCT20", "KXINX", "Financials", "KXINX-26OCT20-B1")
    assert (c.side, c.price, c.fav_best_ask) == ("yes", 0.70, 0.72)
    assert c.close_ts == NOW + timedelta(days=3)


@pytest.mark.parametrize("category", ["Sports", "Politics", "Elections"])
def test_excluded_categories(category):
    e = ok_event(category=category)
    assert eligible(e, e["markets"][0], NOW) is None


def test_combo_series_excluded():
    e = ok_event(series="KXMVECROSSCATEGORY")
    assert eligible(e, e["markets"][0], NOW) is None


def test_combo_collection_field_excluded():
    m = market("KXINX-26OCT20-B1", 0.70, 0.72, CLOSE_OK, mve_collection_ticker="KXMVEX")
    e = ok_event(markets=[m])
    assert eligible(e, m, NOW) is None


def test_inactive_market_excluded():
    m = market("KXINX-26OCT20-B1", 0.70, 0.72, CLOSE_OK, status="closed")
    assert eligible(ok_event(markets=[m]), m, NOW) is None


@pytest.mark.parametrize("delta,ok", [
    (timedelta(hours=6), True), (timedelta(hours=6) - timedelta(minutes=1), False),
    (timedelta(days=60), True), (timedelta(days=60, minutes=1), False),
])
def test_close_window_boundaries(delta, ok):
    m = market("KXINX-26OCT20-B1", 0.70, 0.72, iso(NOW + delta))
    assert (eligible(ok_event(markets=[m]), m, NOW) is not None) == ok


@pytest.mark.parametrize("category_value", [None, ""])
def test_missing_or_empty_category_excluded(category_value):
    e = ok_event()
    if category_value is None:
        del e["category"]
    else:
        e["category"] = category_value
    assert eligible(e, e["markets"][0], NOW) is None

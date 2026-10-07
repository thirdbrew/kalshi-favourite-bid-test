import random
from datetime import date, datetime, timezone

from ledger.sampling import sample_markets
from ledger.universe import Candidate

CLOSE = datetime(2026, 10, 25, tzinfo=timezone.utc)


def cands(event_ticker, n):
    return [Candidate(event_ticker, "KXS", "Financials", f"{event_ticker}-M{i:02d}", CLOSE, "yes", 0.7, 0.72)
            for i in range(n)]


def tickers(cs):
    return [c.market_ticker for c in cs]


def test_same_date_same_sample_regardless_of_input_order():
    pool = cands("EV1", 10) + cands("EV2", 7)
    shuffled = pool[:]
    random.Random(1).shuffle(shuffled)
    d = date(2026, 10, 26)
    assert tickers(sample_markets(pool, d)) == tickers(sample_markets(shuffled, d))


def test_at_most_two_per_event_and_small_events_kept_whole():
    pool = cands("EV1", 10) + cands("EV2", 1)
    out = sample_markets(pool, date(2026, 10, 26))
    assert sum(c.event_ticker == "EV1" for c in out) == 2
    assert [c.market_ticker for c in out if c.event_ticker == "EV2"] == ["EV2-M00"]


def test_different_dates_draw_different_samples():
    pool = cands("EV1", 10)
    draws = {tuple(tickers(sample_markets(pool, date(2026, 10, d)))) for d in range(1, 15)}
    assert len(draws) > 1


def test_no_duplicates():
    out = sample_markets(cands("EV1", 10), date(2026, 10, 26))
    assert len(set(tickers(out))) == len(out)

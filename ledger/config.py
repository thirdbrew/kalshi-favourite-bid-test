"""Constants for the paper ledger. Every number here comes from PREREGISTRATION.md (R1-R10)."""
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")
BASE_URL = "https://external-api.kalshi.com/trade-api/v2"
USER_AGENT = "kalshi-favourite-ledger/0.1 (read-only research)"

# R1 universe
EXCLUDED_CATEGORIES = frozenset({"Sports", "Politics", "Elections"})
COMBO_PREFIX = "KXMVE"
MIN_TIME_TO_CLOSE = timedelta(hours=6)
MAX_TIME_TO_CLOSE = timedelta(days=60)
MIN_TWO_SIDED_BID = 0.01
MAX_TWO_SIDED_ASK = 0.99
FAV_MIN_BID = 0.50
FAV_MAX_BID = 0.99

# R2 sampling
MARKETS_PER_EVENT = 2

# R3 paper bid
BID_SIZE = 10.0
BID_LIFE = timedelta(hours=24)
SCAN_WINDOW_START = time(9, 55)
SCAN_WINDOW_END = time(12, 0)

# R6 periods: (label, first scan date, last scan date), ET dates, inclusive.
# Dates before the first period are labelled "dev" and never counted.
PERIODS = (
    ("trial", date(2026, 10, 19), date(2026, 10, 25)),
    ("p1", date(2026, 10, 26), date(2026, 12, 2)),
    ("buffer", date(2026, 12, 3), date(2027, 1, 3)),
    ("p2", date(2027, 1, 4), date(2027, 2, 24)),
)
FIRST_TRACKED_DATE = PERIODS[0][1]
LAST_SCAN_DATE = PERIODS[-1][2]
FREEZES = {
    "p1": datetime(2026, 12, 4, 6, 0, tzinfo=ET),
    "p2": datetime(2027, 2, 26, 6, 0, tzinfo=ET),
}
# C6: a fill counts only if its market's scheduled close (close_ts stored at bid time) is at or
# before freeze − SETTLEMENT_ALLOWANCE
SETTLEMENT_ALLOWANCE = timedelta(hours=48)

# R7-R9 statistics
MIN_EVENTS = 300
MAX_HALF_WIDTH_CENTS = 3.0
DROP_TOP_EVENTS = 5
N_BOOT = 2000
BOOT_SEED = 20261026
BH_Q = 0.10
MIN_CELL_EVENTS = 10  # secondary cells with fewer events are reported but not tested
PRICE_BANDS = (("50-70", 50, 70), ("71-90", 71, 90), ("91-99", 91, 99))
TTC_BUCKETS = (("<=1d", timedelta(days=1)), ("1-7d", timedelta(days=7)), ("7-60d", timedelta(days=60)))

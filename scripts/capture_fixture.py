"""One-off: save a real Kalshi trade record as tests/fixtures/reference_trades.json (read-only GETs).
Picks a quiet market (20-2,000 trades in its 24h window) so the fixture stays small."""
import json
import statistics
from collections import Counter
from datetime import timedelta
from pathlib import Path

from ledger.clock import iso, parse_ts
from ledger.kalshi import KalshiClient

client = KalshiClient()
recent = client.get("/markets/trades", {"limit": 1000})["trades"]
no_takers = Counter(t["ticker"] for t in recent if t["taker_outcome_side"] == "no" and not t["is_block_trade"])
for ticker, _ in sorted(no_takers.items(), key=lambda kv: kv[1]):
    if no_takers[ticker] < 2:
        continue
    end = max(parse_ts(t["created_time"]) for t in recent if t["ticker"] == ticker) + timedelta(seconds=1)
    start = end - timedelta(hours=24)
    trades = client.paged("/markets/trades", {"ticker": ticker, "min_ts": int(start.timestamp()),
                                              "max_ts": int(end.timestamp()) + 1, "limit": 1000}, "trades")
    no_taker = [float(t["yes_price_dollars"]) for t in trades if t["taker_outcome_side"] == "no"]
    if 20 <= len(trades) <= 2000 and len(no_taker) >= 5:
        break
else:
    raise SystemExit("no quiet market found in the latest 1,000 trades; rerun later")
price = round(statistics.median(no_taker), 2)
out = {"ticker": ticker, "side": "yes", "price": price, "start": iso(start), "end": iso(end), "trades": trades}
Path("tests/fixtures").mkdir(parents=True, exist_ok=True)
Path("tests/fixtures/reference_trades.json").write_text(json.dumps(out, indent=1))
print(f"{ticker}: {len(trades)} trades, YES bid at {price}, window {iso(start)} -> {iso(end)}")

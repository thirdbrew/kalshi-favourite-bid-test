"""Connectivity check for GitHub's runners (build step 1). Read-only; writes nothing."""
import sys

from ledger.kalshi import KalshiClient


def main() -> int:
    client = KalshiClient()
    cutoff = client.get("/historical/cutoff")
    events = client.get("/events", {"status": "open", "with_nested_markets": "true", "limit": 200})
    trades = client.get("/markets/trades", {"limit": 100})
    n_events, n_trades = len(events.get("events") or []), len(trades.get("trades") or [])
    print(f"trades cutoff={cutoff.get('trades_created_ts')} events on first page={n_events} "
          f"recent trades={n_trades} requests={client.requests_made} retries={client.retries}")
    return 0 if n_events and n_trades else 1


if __name__ == "__main__":
    sys.exit(main())

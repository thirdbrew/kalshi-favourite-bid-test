"""Test doubles shared by the orchestration tests. No network."""


class FakeClient:
    """Routes: {path: body | callable(params) -> body | Exception}. paged() ignores cursors."""

    def __init__(self, routes):
        self.routes = routes
        self.calls = []

    def get(self, path, params=None):
        self.calls.append((path, dict(params or {})))
        if path not in self.routes:
            raise AssertionError(f"unexpected request: {path}")
        handler = self.routes[path]
        result = handler(dict(params or {})) if callable(handler) else handler
        if isinstance(result, Exception):
            raise result
        return result

    def paged(self, path, params, key, max_pages=2000):
        return list(self.get(path, params).get(key) or [])


def market(ticker, yes_bid, yes_ask, close_time, status="active", **extra):
    return {"ticker": ticker, "status": status, "close_time": close_time,
            "yes_bid_dollars": f"{yes_bid:.4f}", "yes_ask_dollars": f"{yes_ask:.4f}", **extra}


def event(event_ticker, series_ticker, category, markets):
    return {"event_ticker": event_ticker, "series_ticker": series_ticker, "category": category,
            "markets": markets}


def trade(ts, yes_price, count, taker_outcome_side, is_block=False, trade_id=None):
    return {"trade_id": trade_id or f"{ts}-{yes_price}-{count}-{taker_outcome_side}",
            "created_time": ts, "yes_price_dollars": f"{yes_price:.4f}",
            "no_price_dollars": f"{1 - yes_price:.4f}", "count_fp": f"{count:.2f}",
            "taker_outcome_side": taker_outcome_side, "is_block_trade": is_block}

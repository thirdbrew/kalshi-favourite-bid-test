"""Read-only client for Kalshi's public REST API.

Constitution rule 1: this module only ever reads public market data. It sends GET requests,
never logs in, and has no way to place, change or cancel anything.
tests/test_safety_rail.py fails the build if that stops being true anywhere in ledger/.
"""
import time

import requests

from ledger import config


class KalshiError(RuntimeError):
    pass


class NotFound(KalshiError):
    pass


def is_transient(e: Exception) -> bool:
    """True for a KalshiError other than NotFound (an outage, rate limit or bad page), which may
    pass on a retry and so counts toward a run's consecutive-failure abort. NotFound and malformed
    data (KeyError, ValueError, TypeError) fail the same way every run: callers record them and
    skip without touching the counter, so a few bad items cannot starve the healthy ones."""
    return isinstance(e, KalshiError) and not isinstance(e, NotFound)


class KalshiClient:
    def __init__(self, base_url=config.BASE_URL, min_interval=0.34, max_attempts=8,
                 session=None, sleep=time.sleep, clock=time.monotonic):
        self._base_url = base_url.rstrip("/")
        self._min_interval = min_interval
        self._max_attempts = max_attempts
        self._session = session or requests.Session()
        self._session.headers.update({"User-Agent": config.USER_AGENT})
        self._sleep = sleep
        self._clock = clock
        self._last = None
        self.requests_made = 0
        self.retries = 0

    def _throttle(self):
        if self._last is not None:
            wait = self._min_interval - (self._clock() - self._last)
            if wait > 0:
                self._sleep(wait)
        self._last = self._clock()

    def get(self, path, params=None):
        """GET one page. 404 -> NotFound; 429, 5xx and connection errors retry with backoff."""
        url = self._base_url + path
        delay = 1.0
        for _ in range(self._max_attempts):
            self._throttle()
            self.requests_made += 1
            try:
                response = self._session.get(url, params=params, timeout=40)
            except requests.RequestException:
                response = None
            if response is not None:
                if response.status_code == 200:
                    try:
                        return response.json()
                    except ValueError:
                        # Non-JSON 200 response, treat as transient failure
                        pass
                elif response.status_code == 404:
                    raise NotFound(f"404 {path}")
                elif response.status_code != 429 and response.status_code < 500:
                    raise KalshiError(f"HTTP {response.status_code} {path}: {response.text[:200]}")
            self.retries += 1
            self._sleep(delay)
            delay = min(delay * 2, 60.0)
        raise KalshiError(f"gave up after {self._max_attempts} attempts: {path}")

    def paged(self, path, params, key, max_pages=2000):
        """Follow Kalshi's cursor pagination and return every item under `key`."""
        items = []
        page_params = dict(params)
        for _ in range(max_pages):
            body = self.get(path, page_params)
            if not isinstance(body, dict):
                raise KalshiError(f"non-object page body: {path}")
            items.extend(body.get(key) or [])
            cursor = body.get("cursor")
            if not cursor:
                return items
            page_params = dict(params, cursor=cursor)
        raise KalshiError(f"more than {max_pages} pages: {path}")

import pytest
import requests

from ledger.kalshi import KalshiClient, KalshiError, NotFound


class FakeResponse:
    def __init__(self, status_code, body=None, text="", json_error=False):
        self.status_code = status_code
        self._body = body or {}
        self.text = text
        self.json_error = json_error

    def json(self):
        if self.json_error:
            raise ValueError("invalid json")
        return self._body


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.headers = {}
        self.calls = []

    def get(self, url, params=None, timeout=None):
        self.calls.append((url, params))
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


class FakeTime:
    def __init__(self):
        self.now = 1000.0
        self.slept = []

    def clock(self):
        return self.now

    def sleep(self, s):
        self.slept.append(s)
        self.now += s


def make(responses, **kw):
    t = FakeTime()
    s = FakeSession(responses)
    return KalshiClient(base_url="https://x/v2", session=s, sleep=t.sleep, clock=t.clock, **kw), s, t


def test_client_exposes_only_reads():
    public = {n for n in dir(KalshiClient) if not n.startswith("_")}
    assert public == {"get", "paged"}


def test_get_returns_json_and_counts_requests():
    c, s, _ = make([FakeResponse(200, {"a": 1})])
    assert c.get("/p", {"k": "v"}) == {"a": 1}
    assert s.calls == [("https://x/v2/p", {"k": "v"})]
    assert c.requests_made == 1
    assert s.headers["User-Agent"].startswith("kalshi-favourite-ledger")


def test_404_raises_not_found():
    c, _, _ = make([FakeResponse(404)])
    with pytest.raises(NotFound):
        c.get("/markets/NOPE")


def test_429_then_200_retries_with_backoff():
    c, _, t = make([FakeResponse(429), FakeResponse(200, {"ok": True})])
    assert c.get("/p") == {"ok": True}
    assert 1.0 in t.slept
    assert c.retries == 1


def test_connection_error_is_retried():
    c, _, _ = make([requests.ConnectionError("boom"), FakeResponse(200, {"ok": True})])
    assert c.get("/p") == {"ok": True}


def test_400_raises_immediately():
    c, s, _ = make([FakeResponse(400, text="bad")])
    with pytest.raises(KalshiError):
        c.get("/p")
    assert len(s.calls) == 1


def test_gives_up_after_max_attempts():
    c, s, _ = make([FakeResponse(500)] * 3, max_attempts=3)
    with pytest.raises(KalshiError):
        c.get("/p")
    assert len(s.calls) == 3


def test_throttle_spaces_requests():
    c, _, t = make([FakeResponse(200), FakeResponse(200)], min_interval=0.34)
    c.get("/a")
    c.get("/b")
    assert t.slept == [pytest.approx(0.34)]


def test_paged_follows_cursor():
    c, s, _ = make([FakeResponse(200, {"items": [1, 2], "cursor": "c1"}),
                    FakeResponse(200, {"items": [3], "cursor": ""})])
    assert c.paged("/list", {"limit": 2}, "items") == [1, 2, 3]
    assert s.calls[1][1] == {"limit": 2, "cursor": "c1"}


def test_non_json_200_is_retried():
    c, _, t = make([FakeResponse(200, json_error=True), FakeResponse(200, {"ok": True})])
    assert c.get("/p") == {"ok": True}
    assert 1.0 in t.slept
    assert c.retries == 1


def test_non_json_200_every_time_raises_kalshi_error():
    c, s, _ = make([FakeResponse(200, json_error=True)] * 3, max_attempts=3)
    with pytest.raises(KalshiError):
        c.get("/p")
    assert len(s.calls) == 3


def test_paged_rejects_a_non_object_page_body():
    c, _, _ = make([FakeResponse(200, ["not", "an", "object"])])
    with pytest.raises(KalshiError, match="non-object page body: /list"):
        c.paged("/list", {}, "items")

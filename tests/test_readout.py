from datetime import date, datetime, timezone

import pytest

from ledger import config, readout
from ledger.store import BID_FIELDS, Store

FREEZE = datetime(2026, 12, 4, 11, 0, tzinfo=timezone.utc)


def seed(store):
    """Four p1 bids, one dev bid. A: filled+won. B: filled+lost. C: voided. D: settled after freeze."""
    def b(t, ev, side, price, period="p1"):
        return {f: "" for f in BID_FIELDS} | {
            "bid_id": f"2026-10-26:{t}", "period": period, "scan_ts": "2026-10-26T14:00:00Z",
            "event_ticker": ev, "series_ticker": "KXS", "category": "Financials", "market_ticker": t,
            "close_ts": "2026-10-29T14:00:00Z", "expires_ts": "2026-10-27T14:00:00Z",
            "side": side, "price": price, "fav_best_ask": "", "size": "10"}
    store.write_bids(date(2026, 10, 26), [b("A", "E1", "yes", "0.7000"), b("B", "E2", "no", "0.8000"),
                                          b("C", "E3", "yes", "0.6000"), b("D", "E4", "yes", "0.9500"),
                                          b("X", "E5", "yes", "0.7000", period="dev")])

    def f(t, cons, front):
        return {"bid_id": f"2026-10-26:{t}", "qty_cons": cons, "qty_front": front,
                "maker_coef_cons": "0.000000" if cons != "0" else "",
                "maker_coef_front": "0.000000" if front != "0" else ""}
    store.append_fills(date(2026, 10, 26), [f("A", "10", "10"), f("B", "5", "10"), f("C", "10", "10"),
                                            f("D", "10", "10"), f("X", "10", "10")])
    store.append_settlements([
        {"market_ticker": "A", "status": "settled", "result": "yes", "yes_value": "1.0000", "settled_ts": "2026-11-01T00:00:00Z"},
        {"market_ticker": "B", "status": "settled", "result": "yes", "yes_value": "1.0000", "settled_ts": "2026-11-01T00:00:00Z"},
        {"market_ticker": "C", "status": "voided", "result": "", "yes_value": "", "settled_ts": "2026-11-01T00:00:00Z"},
        {"market_ticker": "D", "status": "settled", "result": "yes", "yes_value": "1.0000", "settled_ts": "2026-12-05T00:00:00Z"},
        {"market_ticker": "X", "status": "settled", "result": "yes", "yes_value": "1.0000", "settled_ts": "2026-11-01T00:00:00Z"},
    ])


def test_load_applies_period_freeze_and_voids(tmp_path):
    store = Store(tmp_path)
    seed(store)
    records, counts = readout.load(store, "p1", FREEZE)
    cons = {r.event_ticker: r for r in records if r.rule == "cons"}
    assert set(cons) == {"E1", "E2"}
    assert cons["E1"].pnl == pytest.approx(10 * (1 - 0.70)) and cons["E1"].band == "50-70" and cons["E1"].ttc == "1-7d"
    assert cons["E2"].pnl == pytest.approx(5 * (0 - 0.80))
    assert counts["bids"] == 4 and counts["voided_cons"] == 1 and counts["unsettled_cons"] == 1


def test_primary_is_inconclusive_with_two_events(tmp_path):
    store = Store(tmp_path)
    seed(store)
    records, _ = readout.load(store, "p1", FREEZE)
    prim = readout.primary(records)
    assert prim["label"] == "INCONCLUSIVE" and prim["n_events"] == 2
    assert prim["mean"] == pytest.approx(100 * (3.0 - 4.0) / 15)


def test_primary_pass_when_thresholds_lowered(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "MIN_EVENTS", 3)
    monkeypatch.setattr(config, "DROP_TOP_EVENTS", 1)
    recs = [readout.FillRecord("cons", f"E{i}", "Financials", "50-70", "1-7d", 10, 0.2 + 0.01 * i)
            for i in range(5)]
    recs += [readout.FillRecord("front", f"E{i}", "Financials", "50-70", "1-7d", 10, 0.1) for i in range(5)]
    assert readout.primary(recs)["label"] == "PASS"


def test_band_and_ttc_edges():
    assert readout.band_of(0.50) == "50-70" and readout.band_of(0.71) == "71-90" and readout.band_of(0.99) == "91-99"
    t0 = datetime(2026, 10, 26, tzinfo=timezone.utc)
    assert readout.ttc_of(t0, datetime(2026, 10, 27, tzinfo=timezone.utc)) == "<=1d"
    assert readout.ttc_of(t0, datetime(2026, 11, 20, tzinfo=timezone.utc)) == "7-60d"


def test_secondary_skips_small_cells():
    recs = [readout.FillRecord("cons", "E1", "Financials", "50-70", "1-7d", 10, 0.2)]
    cells = readout.secondary(recs)
    assert all(c["p"] is None for c in cells)


def test_main_renders_markdown(tmp_path, capsys):
    store = Store(tmp_path)
    seed(store)
    assert readout.main(["p1", "--data", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "# Readout: p1" in out and "## Verdict: **INCONCLUSIVE**" in out and "## Operations" in out
    assert "| fill rate, cons | 100.0% |" in out  # all 4 p1 bids filled under both rules


def test_secondary_treats_nan_p_as_untested(monkeypatch):
    recs = [readout.FillRecord("cons", f"E{i}", "Financials", "50-70", "1-7d", 10, 0.2 + 0.01 * i)
            for i in range(config.MIN_CELL_EVENTS)]
    monkeypatch.setattr(readout, "bootstrap_p", lambda boot: float("nan"))
    cells = readout.secondary(recs)
    assert all(c["p"] is None for c in cells)
    # No exception should be raised, and no cells should have been passed to bh_reject

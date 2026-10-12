"""Readout for one period (R5-R9).

Usage: python -m ledger.readout p1 > reports/readout-p1.md
Run `python -m ledger.settle --all` first so every settled market is recorded.

A period with a registered freeze (p1, p2) is read out only after that freeze and only at it.
`--exploratory` lifts both guards and labels the verdict as not the registered readout.
"""
import argparse
import statistics
import sys
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from ledger import config
from ledger.clock import parse_ts, period_dates, to_et
from ledger.pnl import fill_pnl
from ledger.stats import (EventTotal, bh_reject, bootstrap_means, bootstrap_p, decide, drop_top,
                          mean_cents, percentile_ci)
from ledger.store import Store

RULES = ("cons", "front")
# Every count the readout reports, in table order; each is rendered even when it is 0.
COUNT_KEYS = ("bids", "not_replayed") + tuple(
    f"{name}_{rule}" for rule in RULES
    for name in ("filled", "voided", "scheduled_after_cutoff", "settled_after_freeze", "no_settlement_row"))


@dataclass(frozen=True)
class FillRecord:
    rule: str
    event_ticker: str
    category: str
    band: str
    ttc: str
    qty: float
    pnl: float


def band_of(price: float) -> str:
    cents = round(price * 100)
    for label, lo, hi in config.PRICE_BANDS:
        if lo <= cents <= hi:
            return label
    return "out-of-range"


def ttc_of(scan_ts: datetime, close_ts: datetime) -> str:
    gap = close_ts - scan_ts
    for label, limit in config.TTC_BUCKETS:
        if gap <= limit:
            return label
    return "out-of-range"


def load(store, period: str, freeze: datetime) -> tuple[list[FillRecord], dict]:
    """One record per (bid, rule) with a fill whose market was scheduled to close by
    freeze - SETTLEMENT_ALLOWANCE (C6) and settled before the freeze."""
    settlements = store.read_settlements()
    cutoff = freeze - config.SETTLEMENT_ALLOWANCE
    records, counts = [], defaultdict(int, {k: 0 for k in COUNT_KEYS})
    for d in store.bid_dates():
        bids = [b for b in store.read_bids(d) if b["period"] == period]
        if not bids:
            continue
        fills = store.read_fills(d)
        for bid in bids:
            counts["bids"] += 1
            f = fills.get(bid["bid_id"])
            if f is None:
                counts["not_replayed"] += 1
                continue
            s = settlements.get(bid["market_ticker"])
            for rule in RULES:
                qty = float(f[f"qty_{rule}"])
                if qty <= 0:
                    continue
                counts[f"filled_{rule}"] += 1
                if parse_ts(bid["close_ts"]) > cutoff:
                    # C6: decided by the close scheduled at bid time, never by when it settled.
                    counts[f"scheduled_after_cutoff_{rule}"] += 1
                    continue
                if s is not None and s["status"] == "voided":
                    counts[f"voided_{rule}"] += 1
                    continue
                if s is None:
                    counts[f"no_settlement_row_{rule}"] += 1
                    continue
                if parse_ts(s["settled_ts"]) >= freeze:
                    counts[f"settled_after_freeze_{rule}"] += 1
                    continue
                pnl = fill_pnl(bid["side"], float(bid["price"]), qty, float(s["yes_value"]),
                               float(f[f"maker_coef_{rule}"] or 0))
                records.append(FillRecord(rule, bid["event_ticker"], bid["category"],
                                          band_of(float(bid["price"])),
                                          ttc_of(parse_ts(bid["scan_ts"]), parse_ts(bid["close_ts"])),
                                          qty, pnl))
    return records, dict(counts)


def event_totals(records: list[FillRecord], rule: str) -> list[EventTotal]:
    pnl, qty = defaultdict(float), defaultdict(float)
    for r in records:
        if r.rule == rule:
            pnl[r.event_ticker] += r.pnl
            qty[r.event_ticker] += r.qty
    return [EventTotal(e, pnl[e], qty[e]) for e in sorted(pnl)]


def primary(records: list[FillRecord]) -> dict:
    cons, front = event_totals(records, "cons"), event_totals(records, "front")
    lo, hi = percentile_ci(bootstrap_means(cons)) if cons else (float("nan"), float("nan"))
    out = {"n_events": len(cons), "contracts": sum(e.qty for e in cons), "mean": mean_cents(cons),
           "lo": lo, "hi": hi, "front_mean": mean_cents(front), "drop_top_mean": mean_cents(drop_top(cons))}
    out["label"] = decide(out["n_events"], lo, hi, out["front_mean"], out["drop_top_mean"])
    return out


def secondary(records: list[FillRecord]) -> list[dict]:
    import math
    cells = []
    for dim in ("category", "band", "ttc"):
        for rule in RULES:
            for key in sorted({getattr(r, dim) for r in records if r.rule == rule}):
                ev = event_totals([r for r in records if getattr(r, dim) == key], rule)
                cell = {"dim": dim, "cell": key, "rule": rule, "n_events": len(ev), "mean": mean_cents(ev),
                        "lo": float("nan"), "hi": float("nan"), "p": None}
                if len(ev) >= config.MIN_CELL_EVENTS:
                    boot = bootstrap_means(ev)
                    cell["lo"], cell["hi"] = percentile_ci(boot)
                    cell["p"] = bootstrap_p(boot)
                    if math.isnan(cell["p"]):
                        cell["p"] = None
                cells.append(cell)
    tested = [c for c in cells if c["p"] is not None]
    for c, flag in zip(tested, bh_reject([c["p"] for c in tested])):
        c["bh"] = flag
    return cells


def operations(store, period: str) -> dict:
    first, last = period_dates(period)
    minutes = []
    for d in store.bid_dates():
        rows = store.read_bids(d)
        if first <= d <= last and rows:
            t = to_et(parse_ts(rows[0]["scan_ts"])).time()
            minutes.append(t.hour * 60 + t.minute)
    runs = [r for r in store.read_runs() if first.isoformat() <= r["scan_date"] <= last.isoformat()]
    return {"missed": sorted(d for d in store.missed_dates() if first <= d <= last),
            "scan_minutes": minutes, "runs": len(runs),
            "errors": sum(int(r["errors"]) for r in runs), "requests": sum(int(r["requests"]) for r in runs)}


def _hhmm(minutes: float) -> str:
    return f"{int(minutes) // 60:02d}:{int(minutes) % 60:02d}"


def render(period: str, freeze: datetime, prim: dict, counts: dict, cells: list[dict], ops: dict,
           exploratory: bool = False) -> str:
    verdict = f"## Verdict: **{prim['label']}**"
    if exploratory:
        verdict += " (EXPLORATORY — not the registered readout)"
    lines = [
        f"# Readout: {period}",
        "",
        f"Freeze: {freeze.isoformat()} · rules: PREREGISTRATION.md · conservative fills are primary.",
        "",
        verdict,
        "",
        "| metric | value |",
        "|---|---|",
        f"| filled events, conservative | {prim['n_events']} |",
        f"| contracts, conservative | {prim['contracts']:g} |",
        f"| mean net ¢/contract, conservative | {prim['mean']:.2f} |",
        f"| 95% CI, event bootstrap ({config.N_BOOT}, seed {config.BOOT_SEED}) | [{prim['lo']:.2f}, {prim['hi']:.2f}] |",
        f"| mean, front-of-queue | {prim['front_mean']:.2f} |",
        f"| mean after dropping the top {config.DROP_TOP_EVENTS} events | {prim['drop_top_mean']:.2f} |",
        "",
        "## Counts",
        "",
        "| count | value |",
        "|---|---|",
    ]
    keys = list(COUNT_KEYS) + sorted(k for k in counts if k not in COUNT_KEYS)
    lines += [f"| {k} | {counts.get(k, 0)} |" for k in keys]
    if counts.get("bids"):
        lines += [f"| fill rate, {rule} | {100 * counts.get(f'filled_{rule}', 0) / counts['bids']:.1f}% |"
                  for rule in RULES]
    lines += ["", f"## Secondary (descriptive; BH q = {config.BH_Q}; cells under {config.MIN_CELL_EVENTS} events untested)",
              "", "| dimension | cell | rule | events | mean ¢ | 95% CI | p | BH |", "|---|---|---|---|---|---|---|---|"]
    for c in cells:
        p = "—" if c["p"] is None else f"{c['p']:.3f}"
        bh = "—" if c["p"] is None else ("reject" if c.get("bh") else "—")
        lines.append(f"| {c['dim']} | {c['cell']} | {c['rule']} | {c['n_events']} | {c['mean']:.2f} | "
                     f"[{c['lo']:.2f}, {c['hi']:.2f}] | {p} | {bh} |")
    m = ops["scan_minutes"]
    spread = f"{_hhmm(min(m))} / {_hhmm(statistics.median(m))} / {_hhmm(max(m))}" if m else "no scans"
    lines += ["", "## Operations", "",
              f"- Missed days: {len(ops['missed'])} ({', '.join(d.isoformat() for d in ops['missed']) or 'none'})",
              f"- Scan start ET (min / median / max): {spread}",
              f"- Runs: {ops['runs']} · API requests: {ops['requests']} · step errors: {ops['errors']}", ""]
    return "\n".join(lines)


def main(argv=None, now_utc: datetime | None = None) -> int:
    ap = argparse.ArgumentParser(description="Readout for one period.")
    ap.add_argument("period", choices=[p[0] for p in config.PERIODS])
    ap.add_argument("--freeze", help="ISO timestamp; required for periods with no registered freeze")
    ap.add_argument("--exploratory", action="store_true",
                    help="allow an early read or a non-registered freeze; the verdict is labelled exploratory")
    ap.add_argument("--data", default="data")
    a = ap.parse_args(argv)
    registered = config.FREEZES.get(a.period)
    if registered is not None and not a.exploratory:
        if a.freeze:
            ap.error(f"--freeze may not override the registered freeze for {a.period}; use --exploratory")
        now = now_utc or datetime.now(timezone.utc)
        if now < registered:
            ap.error(f"{a.period} freezes at {registered.isoformat()}; refusing to read out early (use --exploratory)")
    freeze = parse_ts(a.freeze) if a.freeze else registered
    if freeze is None:
        ap.error("--freeze is required for this period")
    store = Store(Path(a.data))
    records, counts = load(store, a.period, freeze)
    print(render(a.period, freeze, primary(records), counts, secondary(records), operations(store, a.period),
                 exploratory=a.exploratory))
    return 0


if __name__ == "__main__":
    sys.exit(main())

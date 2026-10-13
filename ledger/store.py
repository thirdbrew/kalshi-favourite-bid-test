"""Append-only CSV storage under data/. Bid files are written once and never rewritten (R3)."""
import csv
import io
import os
from datetime import date
from pathlib import Path

BID_FIELDS = ["bid_id", "period", "scan_ts", "event_ticker", "series_ticker", "category",
              "market_ticker", "close_ts", "expires_ts", "side", "price", "fav_best_ask", "size"]
FILL_FIELDS = ["bid_id", "qty_cons", "qty_front", "first_fill_ts_cons", "first_fill_ts_front",
               "maker_coef_cons", "maker_coef_front", "n_window_trades", "tape_source", "replay_ts"]
SETTLE_FIELDS = ["market_ticker", "status", "result", "yes_value", "settled_ts"]
MISSED_FIELDS = ["scan_date", "reason"]
RUN_FIELDS = ["run_ts", "scan_date", "period", "scanned", "replayed", "settled", "missed_recorded",
              "requests", "retries", "errors"]


def _read(path: Path) -> list[dict]:
    if not path.exists():
        return []

    # Read file as text; if it doesn't end with "\n", ignore the incomplete last row IN MEMORY ONLY
    with path.open("r", newline="", encoding="utf-8") as f:
        content = f.read()

    # If content is non-empty but doesn't end with "\n", ignore everything after last "\n"
    if content and content[-1] != "\n":
        last_newline = content.rfind("\n")
        if last_newline >= 0:
            content = content[:last_newline + 1]
        else:
            content = ""

    # Parse kept text with csv.DictReader over StringIO
    return list(csv.DictReader(io.StringIO(content)))


def _append(path: Path, fields: list[str], rows: list[dict]) -> None:
    if not rows:
        return
    path.parent.mkdir(parents=True, exist_ok=True)

    if path.exists():
        with path.open("rb") as f:
            data = f.read()
        # Refuse a file written under another schema before touching it: appended rows would land
        # under the wrong columns. Only a complete first line is a header; a file with no newline
        # at all is a half-written header, repaired below like any other fragment.
        newline = data.find(b"\n")
        if newline >= 0:
            first_line = data[:newline].decode("utf-8").rstrip("\r")
            if first_line != ",".join(fields):
                raise ValueError(f"{path}: header {first_line!r} != expected {fields}")
        # Repair incomplete last row by truncating in place
        if data and not data.endswith(b"\n"):
            last_newline = data.rfind(b"\n")
            os.truncate(path, last_newline + 1 if last_newline >= 0 else 0)

    # File is "new" if it doesn't exist or is empty
    new = not path.exists() or path.stat().st_size == 0

    # Build payload in memory
    output = io.StringIO()
    w = csv.DictWriter(output, fieldnames=fields, lineterminator="\n")
    if new:
        w.writeheader()
    w.writerows(rows)

    # Write payload with single write
    with path.open("a", encoding="utf-8", newline="") as f:
        f.write(output.getvalue())


class Store:
    def __init__(self, root):
        self.root = Path(root)

    def _bids_path(self, d: date) -> Path:
        return self.root / "bids" / f"{d.isoformat()}.csv"

    def _fills_path(self, d: date) -> Path:
        return self.root / "fills" / f"{d.isoformat()}.csv"

    # bids
    def has_bids(self, d: date) -> bool:
        return self._bids_path(d).exists()

    def write_bids(self, d: date, rows: list[dict]) -> None:
        path = self._bids_path(d)
        if path.exists():
            raise FileExistsError(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        with tmp.open("w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=BID_FIELDS, lineterminator="\n")
            w.writeheader()
            w.writerows(rows)
        os.replace(tmp, path)

    def bid_dates(self) -> list[date]:
        folder = self.root / "bids"
        if not folder.exists():
            return []
        return sorted(date.fromisoformat(p.stem) for p in folder.glob("*.csv"))

    def read_bids(self, d: date) -> list[dict]:
        return _read(self._bids_path(d))

    # fills
    def read_fills(self, d: date) -> dict[str, dict]:
        out = {}
        for r in _read(self._fills_path(d)):
            if r["bid_id"] not in out:
                out[r["bid_id"]] = r
        return out

    def append_fills(self, d: date, rows: list[dict]) -> None:
        have = self.read_fills(d)
        seen = set(have.keys())
        to_write = []
        for r in rows:
            if r["bid_id"] not in seen:
                to_write.append(r)
                seen.add(r["bid_id"])
        _append(self._fills_path(d), FILL_FIELDS, to_write)

    # settlements
    def read_settlements(self) -> dict[str, dict]:
        out = {}
        for r in _read(self.root / "settlements.csv"):
            if r["market_ticker"] not in out:
                out[r["market_ticker"]] = r
        return out

    def append_settlements(self, rows: list[dict]) -> None:
        have = self.read_settlements()
        seen = set(have.keys())
        to_write = []
        for r in rows:
            if r["market_ticker"] not in seen:
                to_write.append(r)
                seen.add(r["market_ticker"])
        _append(self.root / "settlements.csv", SETTLE_FIELDS, to_write)

    # missed days and run log
    def missed_dates(self) -> set[date]:
        return {date.fromisoformat(r["scan_date"]) for r in _read(self.root / "missed.csv")}

    def append_missed(self, d: date, reason: str) -> None:
        _append(self.root / "missed.csv", MISSED_FIELDS, [{"scan_date": d.isoformat(), "reason": reason}])

    def read_runs(self) -> list[dict]:
        return _read(self.root / "runs.csv")

    def append_run(self, row: dict) -> None:
        _append(self.root / "runs.csv", RUN_FIELDS, [row])

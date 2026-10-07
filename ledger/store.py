"""Append-only CSV storage under data/. Bid files are written once and never rewritten (R3)."""
import csv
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
    with path.open(newline="") as f:
        return list(csv.DictReader(f))


def _append(path: Path, fields: list[str], rows: list[dict]) -> None:
    if not rows:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    new = not path.exists()
    with path.open("a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        if new:
            w.writeheader()
        w.writerows(rows)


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
        with tmp.open("w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=BID_FIELDS)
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
        return {r["bid_id"]: r for r in _read(self._fills_path(d))}

    def append_fills(self, d: date, rows: list[dict]) -> None:
        have = self.read_fills(d)
        _append(self._fills_path(d), FILL_FIELDS, [r for r in rows if r["bid_id"] not in have])

    # settlements
    def read_settlements(self) -> dict[str, dict]:
        return {r["market_ticker"]: r for r in _read(self.root / "settlements.csv")}

    def append_settlements(self, rows: list[dict]) -> None:
        have = self.read_settlements()
        _append(self.root / "settlements.csv", SETTLE_FIELDS,
                [r for r in rows if r["market_ticker"] not in have])

    # missed days and run log
    def missed_dates(self) -> set[date]:
        return {date.fromisoformat(r["scan_date"]) for r in _read(self.root / "missed.csv")}

    def append_missed(self, d: date, reason: str) -> None:
        _append(self.root / "missed.csv", MISSED_FIELDS, [{"scan_date": d.isoformat(), "reason": reason}])

    def read_runs(self) -> list[dict]:
        return _read(self.root / "runs.csv")

    def append_run(self, row: dict) -> None:
        _append(self.root / "runs.csv", RUN_FIELDS, [row])

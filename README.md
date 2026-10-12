# kalshi-favourite-ledger

A pre-registered **paper** test. It asks whether a once-a-day resting bid on the favourite (the side
priced ≥50¢) in non-sports, non-political Kalshi markets earns more than zero per contract at
settlement, after fees, on the fills a hand-placed order would actually get.

- **The rules are in [`PREREGISTRATION.md`](PREREGISTRATION.md).** `ledger/config.py` holds the same
  numbers, and `tests/test_config.py` asserts they match.
- **Read-only.** This code only GETs Kalshi's public market data. It never logs in and has no way to
  place, change or cancel an order. `tests/test_safety_rail.py` fails the build if that changes.
- **Stated prior:** FAIL or INCONCLUSIVE.

## How it runs

`.github/workflows/daily.yml` runs `python -m ledger.run_daily` at 14:00, 15:00 and 16:00 UTC every day:

1. **scan:** only between 09:55 and 12:00 ET, once per date. Writes `data/bids/<date>.csv`.
2. **missed days:** any tracked date with no scan by 12:00 ET goes to `data/missed.csv`. It is never
   backfilled.
3. **replay:** each bid whose 24-hour life has ended is checked against the public trade record,
   giving `data/fills/<date>.csv`.
4. **settle:** filled markets that have settled go to `data/settlements.csv`.
5. **run log:** each run is recorded in `data/runs.csv`. A failed step makes the job fail, and GitHub
   emails the repo owner.

The bot commits `data/` after each run. **Never edit `data/` by hand.** Before pushing code, run
`git pull --rebase` so the bot's data commits stay linear.

## Local setup

```bash
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"
.venv/bin/pytest -q
.venv/bin/python -m ledger.smoke
```

## Weekly check (about 1 hour)

- [ ] Actions → `daily`: every run green this week? Open any red run's log.
- [ ] `data/missed.csv`: any new dates? Each one costs a day of evidence, so find out why.
- [ ] `data/runs.csv`: are `errors` all 0? Does `retries` stay small?
- [ ] Spot-check one fills file. Is `qty_cons` ≤ `qty_front` on every row, and does the fill rate look
      plausible (the build check saw roughly 5–15%)?

## Readouts

Actions → `readout` → Run workflow → choose `p1` (on 2026-12-04) or `p2` (by 2027-03-01). It runs
`ledger.settle --all`, then `ledger.readout`, and commits `reports/readout-<period>.md`.

To see the trial week, run this locally. It only reads data, so nothing needs committing:

```bash
git pull
.venv/bin/python -m ledger.readout trial --freeze 2026-10-26T06:00:00-04:00
```

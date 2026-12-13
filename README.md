# kalshi-favourite-ledger

A forward **paper** test whose rules were fixed before the first counted scan. It asks whether a once-a-day resting bid on the favourite (the side
priced ≥50¢) in non-sports, non-political Kalshi markets earns more than zero per contract at
settlement, after fees, on the fills a hand-placed order would actually get.

- **The rules are the constants in `ledger/config.py`,** pinned by `tests/test_config.py`. That file
  last changed on 2026-10-12 (commit `63afca5`), two weeks before the first counted scan on
  2026-10-26. The plan was to copy the rules into a `PREREGISTRATION.md` before that date. That file
  was never committed, so the code comments that name it point at nothing, and the git history of
  `ledger/config.py` is the only record of when the rules were fixed.
- **Status on 2026-12-13:** period `p1` logged 35 of its 38 scan days (2026-10-26 to 2026-12-02;
  missed: 10-26, 11-29 and 12-02). The daily scan has been paused since 2026-12-07.
  Readout 1 has not been run, so this repo holds no result yet.
- **Read-only.** This code only GETs Kalshi's public market data. It never logs in and has no way to
  place, change or cancel an order. `tests/test_safety_rail.py` fails the build if that changes.
- **Stated prior:** FAIL or INCONCLUSIVE.

## This public copy holds code only

The working repository is private, because it also holds the daily bid, fill and settlement files and
Kalshi's terms do not let me pass its market data on. This copy has the same commits with the `data/`
folder taken out of every one of them, so commit hashes differ from the private repository and the 255
bot commits that only added data are gone. Dates and messages are unchanged. `data/` is in
`.gitignore` here, the cron entries are removed from `daily.yml`, and the `daily`, `readout` and `smoke`
workflows are disabled in this repository's settings, so nothing in this copy collects or publishes
data. The sections below describe the private working repository. To get data, run the collector
yourself.

`tests/fixtures/reference_trades.json` is the one exception: the public trade record of a single
market (96 trades), kept because the replay tests are checked against it.

Not affiliated with or endorsed by Kalshi.

## How it runs

`.github/workflows/daily.yml` runs `python -m ledger.run_daily` every day. The primary trigger is a local
`workflow_dispatch` at 10:02 ET. The cron entries (14:07, 15:07 and 16:07 UTC, plus an early
`America/New_York` entry at 06:15, 06:45, 07:15 and 07:45 ET) are backups: GitHub's scheduled workflows
have run 3-4 hours late on this account (measured 2026-10-15/16), so the early entry lets a late
schedule still land inside the scan window. The 09:55-12:00 ET scan window and the once-per-date rule in
`ledger.run_daily` are unchanged, so extra triggers are harmless:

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
`ledger.settle --all`, then `ledger.readout`, and commits `reports/readout-<period>.md`. No readout
has been committed yet.

To see the trial week, run this locally. It only reads data, so nothing needs committing:

```bash
git pull
.venv/bin/python -m ledger.readout trial --freeze 2026-10-26T06:00:00-04:00
```

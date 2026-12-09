# sectorscan

Daily snapshot of US sector / asset ETFs from the **Futu OpenAPI** → one CSV per trading day.

```
sector-flow-tracker/
├── config.toml            # host/port, rate-limit safety, autype, lookback
├── tickers.txt            # your ETF list (edit this)
├── sectorscan/
│   ├── cli.py             # entry point (argparse, exit codes)
│   ├── pipeline.py        # orchestration: per-ticker fetch -> metrics -> row
│   ├── futu_client.py     # OpenD wrapper: rate limits, retries, paging
│   ├── ratelimit.py       # sliding-window limiter
│   ├── indicators.py      # pure functions: OHLCV, avg volume, daily/weekly SMA
│   ├── tradingday.py      # picks the target session; validates backfill dates
│   ├── tickers.py / config.py / output.py
├── tests/                 # run with: pytest
└── output/                # market_snapshot_YYYY-MM-DD.csv
```

## Setup
1. Run **Futu OpenD** and log in (default `127.0.0.1:11111`).
2. `pip install -e ".[dev]"` (Python 3.11+)
3. Edit `tickers.txt`.

## Usage
```bash
python -m sectorscan                          # latest completed US session
python -m sectorscan --date 2026-11-03        # backfill a missed day
python -m sectorscan --symbols XLK,XLE,GLD    # ad-hoc list
```
Without `--date`, the script uses today's session only if it is after ~16:20 ET and
a trading day; otherwise the previous session, so scheduling time doesn't matter
as long as it's after the close (e.g. 22:00 London). Re-running a date overwrites
its CSV. Exit code: `0` ok, `1` some tickers had errors (CSV still written), `2` fatal.

## CSV columns (the 16 data points + metadata)
`open, close, high, low, prev_close` · `volume, avg_volume_50d` · `net_capital_flow_usd, turnover_usd` ·
`sma_d10/20/50/120/250` · `sma_w10/20/50` · plus `date, ticker, notes`.

## API call budget (N tickers)
| Call | Count | Futu limit |
|---|---|---|
| `request_trading_days` | 1 | 30 / 30s |
| `request_history_kline` (daily bars) | N | 60 / 30s |
| `get_capital_flow` (daily) | N | 30 / 30s ← bottleneck |

Limiters run at 90% of those limits; 30 tickers take roughly a minute.
History K-line also has an **account-based quota of distinct stocks per 7 days**; the
run logs your remaining quota and warns if it's below your ticker count.

## Design decisions you should know about
- **50-day average volume:** Futu exposes no ready-made field I could find, so it is computed
  from the *same* daily-bar response already fetched for the SMAs → **zero extra requests**.
  By default it averages the 50 sessions *before* the target day (`include_target_day_in_avg_volume`
  in config flips this).
- **Weekly SMAs** are built by resampling those daily bars to week-ending-Friday. The current
  partial week uses the target day's close. 430 calendar days of lookback covers both the
  250-day SMA and 50 weekly bars in one request.
- **Net capital flow** = `in_flow` from Futu's daily capital-flow endpoint. This is
  *order-flow* (buy- vs sell-initiated turnover), **not** ETF creations/redemptions. If you
  want fund flows, you'd derive them from shares outstanding × NAV changes (`trust_outstanding_units`
  and `trust_netAssetValue` are in the snapshot) and would need to store snapshots daily.
- **Turnover** is the `turnover` field of Futu's daily K-line (USD for US tickers), so it is exact for
  any backfilled date. **prev_close** comes from the same response as `close` (same adjustment basis).
- **Backfill limits:** daily capital flow is only retained ~1 year by Futu. Beyond that the flow
  cell is blank with a note.
- **Adjustment:** default `qfq` (split/dividend adjusted) keeps SMAs continuous. For today's run
  the latest bar equals raw prices; on backfills, OHLC for older dates can differ slightly from
  raw if a dividend went ex since. Set `autype = "none"` for raw prices.

## Futu version compatibility
Developed against Futu's docs (v10.12)

## Excel view (weekly tabs)
```bash
python -m sectorscan                # 1. collect  -> output/market_snapshot_YYYY-MM-DD.csv
python -m sectorscan.build          # 2. build    -> output/market_view.xlsx (current week's tab)
scripts/run_daily.sh                # both, for cron / Task Scheduler
python -m sectorscan.build --week 2026-W45   # rebuild any past week from its CSVs
```
* One tab per ISO week, rows grouped by ticker (CSV order), dates ascending.
* Python only writes **raw values**; every metric is an Excel **formula** and every colour is a
  **conditional-formatting rule** (edit them in Excel, they apply to all rows).
* The week's tab is **rebuilt** each run (a new day's rows belong in the middle of ticker groups, so
  appending at the bottom would break the order). Older weeks' tabs are never touched.
* Raw columns sit hidden to the right (click the [+] above column R). See the `Guide` tab.
* `examples/` holds a synthetic sample week and `market_view_SAMPLE.xlsx`.

## Report CSV (one row per ticker per day, metrics pre-computed)
```bash
python -m sectorscan                         # 1. collect  -> output/market_snapshot_YYYY-MM-DD.csv
python -m sectorscan.report                  # 2. report   -> appends that day to output/market_report.csv
python -m sectorscan.report --date 2026-11-03  # (re)process one day; re-running replaces that day
python -m sectorscan.report --all            # first-time seed / catch-up for all daily CSVs not yet in the report
scripts/run_daily.sh                         # 1 + 2 for cron / Task Scheduler
```
Columns: `date, ticker, daily_chg, high_vs_prev_close, low_vs_prev_close, candle, volume_ratio_50d,
capital_bias, close_vs_sma_d10/d20/d50/d120/d250/w10/w20/w50, alignment`.
* Ratios are **fractions** (0.0123 = +1.23%) - apply a % number format in Excel. Empty = input missing.
* Each day is processed in isolation: `prev_close` is a column of the daily CSV, so Monday needs nothing
  from Friday's file.
* Normal day = true append. Re-running a day, or backfilling an older one, rewrites the file in date
  order (atomic, each day's ticker order preserved). A report with a different column layout is refused.
* The weekly-tab builder (`sectorscan.build`) is independent and optional; it reads the raw CSVs.

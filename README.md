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
`open, close, high, low` · `volume, avg_volume_50d` · `net_capital_flow_usd, aum_usd` ·
`sma_d10/20/50/120/250` · `sma_w10/20/50` · plus `date, ticker, aum_asof, notes`.

## API call budget (N tickers)
| Call | Count | Futu limit |
|---|---|---|
| `request_trading_days` | 1 | 30 / 30s |
| `get_market_snapshot` (AUM, up to 400 codes) | 1 | 60 / 30s |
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
- **AUM** (`trust_aum`) exists only as a live snapshot, no history. On backfills it is the
  *current* value; `aum_asof` and `notes` say so.
- **Backfill limits:** daily capital flow is only retained ~1 year by Futu. Beyond that the flow
  cell is blank with a note.
- **Adjustment:** default `qfq` (split/dividend adjusted) keeps SMAs continuous. For today's run
  the latest bar equals raw prices; on backfills, OHLC for older dates can differ slightly from
  raw if a dividend went ex since. Set `autype = "none"` for raw prices.

## Not yet verified
Developed against Futu's docs (v10.12) and tested with synthetic data/a fake gateway; it has not
been run against a live OpenD. On first run, compare one ticker's CSV row with the Futu/Moomoo app,
especially `net_capital_flow_usd` (units/currency) and `aum_usd`.

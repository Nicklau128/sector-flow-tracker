"""Turn ONE day's raw snapshot CSV into report-ready metrics and append them to a report CSV.

    python -m sectorscan.report                      # latest daily CSV in output/
    python -m sectorscan.report --date 2026-11-12    # one specific day (re-run = replace that day)
    python -m sectorscan.report --all                # seed/catch up: every daily CSV not yet in the report

Each day is processed in isolation: `prev_close` is already a column of the daily CSV (taken by the
collector from the same Futu response as `close`), so Monday needs nothing from Friday's file.

Report columns (ratios are stored as FRACTIONS, 0.0123 = +1.23% -> format as % in Excel):
    date, ticker, daily_chg, high_vs_prev_close, low_vs_prev_close, candle, volume_ratio_50d,
    capital_bias, close_vs_sma_d10/d20/d50/d120/d250/w10/w20/w50, alignment
A metric is left EMPTY when an input is missing or a denominator is <= 0.
"""
from __future__ import annotations

import argparse
import logging
import math
import os
import sys
from datetime import date
from pathlib import Path

import pandas as pd

log = logging.getLogger(__name__)

SMA_KEYS = ("d10", "d20", "d50", "d120", "d250", "w10", "w20", "w50")
REPORT_COLUMNS = [
    "date", "ticker",
    "daily_chg", "high_vs_prev_close", "low_vs_prev_close",
    "candle", "volume_ratio_50d", "capital_bias",
    *[f"close_vs_sma_{k}" for k in SMA_KEYS],
    "alignment",
]
REQUIRED_INPUT = [
    "date", "ticker", "open", "close", "high", "low", "prev_close", "volume", "avg_volume_50d",
    "net_capital_flow_usd", "turnover_usd", *[f"sma_{k}" for k in SMA_KEYS],
]
DECIMALS = 6
DEFAULT_REPORT = "reports/market_report.csv"


# ------------------------------------------------------------------ pure calculations
def _num(x) -> float | None:
    """float, or None for blank / NaN / inf."""
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


def _ratio(num, den, minus_one: bool = False) -> float | None:
    n, d = _num(num), _num(den)
    if n is None or d is None or d <= 0:
        return None
    return round(n / d - (1 if minus_one else 0), DECIMALS)


def compute_row(rec: dict) -> dict:
    close, open_ = _num(rec.get("close")), _num(rec.get("open"))
    row = {
        "date": rec["date"],
        "ticker": rec["ticker"],
        "daily_chg": _ratio(close, rec.get("prev_close"), True),
        "high_vs_prev_close": _ratio(rec.get("high"), rec.get("prev_close"), True),
        "low_vs_prev_close": _ratio(rec.get("low"), rec.get("prev_close"), True),
        "candle": (None if close is None or open_ is None
                   else "Green" if close > open_ else "Red" if close < open_ else "Flat"),
        "volume_ratio_50d": _ratio(rec.get("volume"), rec.get("avg_volume_50d")),
        "capital_bias": _ratio(rec.get("net_capital_flow_usd"), rec.get("turnover_usd")),
    }
    for k in SMA_KEYS:
        row[f"close_vs_sma_{k}"] = _ratio(close, rec.get(f"sma_{k}"), True)

    s10, s20, s50 = (_num(rec.get(f"sma_{k}")) for k in ("d10", "d20", "d50"))
    if None in (s10, s20, s50):
        row["alignment"] = None
    elif s10 > s20 > s50:
        row["alignment"] = "Bullish"
    elif s10 < s20 < s50:
        row["alignment"] = "Bearish"
    else:
        row["alignment"] = "Mixed"
    return row


def transform_day(day: pd.DataFrame) -> pd.DataFrame:
    """Raw daily snapshot (one row per ticker) -> report rows, same ticker order."""
    missing = [c for c in REQUIRED_INPUT if c not in day.columns]
    if missing:
        raise ValueError(f"daily CSV lacks columns {missing} - re-run the collector for that date "
                         "with the current sectorscan version")
    rows = [compute_row(r) for r in day.to_dict("records")]
    return pd.DataFrame(rows, columns=REPORT_COLUMNS)


# ------------------------------------------------------------------ report file handling
def _ensure_trailing_newline(path: Path) -> None:
    with open(path, "rb+") as f:
        f.seek(0, os.SEEK_END)
        if f.tell() and (f.seek(-1, os.SEEK_END) or f.read(1)) != b"\n":
            f.write(b"\n")


def write_day(report: Path, new: pd.DataFrame) -> str:
    """Add one day's rows. Returns how: created | appended | replaced | inserted."""
    day = str(new["date"].iloc[0])
    if not report.exists():
        report.parent.mkdir(parents=True, exist_ok=True)
        new.to_csv(report, index=False)
        return "created"

    header = pd.read_csv(report, nrows=0).columns.tolist()
    if header != REPORT_COLUMNS:
        raise ValueError(f"{report} has a different column layout than this script writes; "
                         "move it aside or migrate it before appending")
    dates = pd.read_csv(report, usecols=["date"], dtype=str)["date"]

    if dates.empty or day > dates.max():  # normal daily case: true append, file untouched otherwise
        _ensure_trailing_newline(report)
        new.to_csv(report, mode="a", header=False, index=False)
        return "appended"

    # Re-run of an existing day or a backfill of an older day: rebuild in date order, atomically.
    existed = (dates == day).any()
    old = pd.read_csv(report, dtype={"date": str, "ticker": str})
    old = old[old["date"] != day]
    old["_pos"] = old.groupby("date").cumcount()  # keep each day's ticker order
    out = pd.concat([old, new.assign(_pos=range(len(new)))], ignore_index=True)
    out = out.sort_values(["date", "_pos"], kind="stable").drop(columns="_pos")
    tmp = report.with_name(report.name + ".tmp")
    out.to_csv(tmp, index=False)
    os.replace(tmp, report)
    return "replaced" if existed else "inserted"


def daily_csv_path(csv_dir: Path, day: date) -> Path:
    return Path(csv_dir) / f"market_snapshot_{day.isoformat()}.csv"


def available_dates(csv_dir: Path) -> list[date]:
    return sorted(date.fromisoformat(p.stem.removeprefix("market_snapshot_"))
                  for p in Path(csv_dir).glob("market_snapshot_*.csv"))


def process_day(csv_dir: Path, report: Path, day: date) -> str:
    path = daily_csv_path(csv_dir, day)
    if not path.exists():
        raise FileNotFoundError(path)
    raw = pd.read_csv(path)
    found = raw["date"].astype(str).unique().tolist()
    if found != [day.isoformat()]:
        raise ValueError(f"{path.name} contains dates {found}, expected {day.isoformat()}")
    new = transform_day(raw)

    gaps = new[new[["daily_chg", "candle", "volume_ratio_50d", "capital_bias"]].isna().any(axis=1)]
    if len(gaps):
        log.warning("%s: blank core metrics for %s (see 'notes' in %s)",
                    day, ", ".join(gaps["ticker"]), path.name)
    how = write_day(Path(report), new)
    log.info("%s: %s %d rows in %s", day, how, len(new), report)
    return how


# ------------------------------------------------------------------ CLI
def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="sectorscan.report",
                                description="Append one day's report-ready metrics to the report CSV")
    p.add_argument("--csv-dir", default="output", help="folder with market_snapshot_*.csv")
    p.add_argument("--report", default=DEFAULT_REPORT, help="report CSV (default: %(default)s)")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--date", type=date.fromisoformat, help="process this day (default: latest CSV)")
    g.add_argument("--all", action="store_true",
                   help="process every daily CSV whose date is not yet in the report")
    a = p.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(message)s")
    report = Path(a.report)

    try:
        if a.all:
            done = (set(pd.read_csv(report, usecols=["date"], dtype=str)["date"])
                    if report.exists() else set())
            todo = [d for d in available_dates(a.csv_dir) if d.isoformat() not in done]
            if not todo:
                log.info("Report already contains every daily CSV")
            for d in todo:  # ascending -> each one is a plain append
                process_day(a.csv_dir, report, d)
        else:
            days = available_dates(a.csv_dir)
            if not a.date and not days:
                raise FileNotFoundError(f"No market_snapshot_*.csv in {a.csv_dir}")
            process_day(a.csv_dir, report, a.date or days[-1])
    except Exception as e:  # noqa: BLE001
        logging.error("Fatal: %s", e)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())

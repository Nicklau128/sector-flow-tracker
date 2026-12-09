from datetime import date
from pathlib import Path

import pandas as pd
import pytest

from sectorscan.report import REPORT_COLUMNS, compute_row, main, transform_day, write_day

CSV = Path(__file__).parent.parent / "examples" / "csv"


def rec(**kw):
    base = dict(date="2026-11-12", ticker="XLK", open=100.0, close=102.0, high=103.0, low=99.0,
                prev_close=100.0, volume=2_000_000, avg_volume_50d=1_000_000,
                net_capital_flow_usd=-5e6, turnover_usd=2e8,
                sma_d10=101.0, sma_d20=100.0, sma_d50=95.0, sma_d120=90.0, sma_d250=80.0,
                sma_w10=100.0, sma_w20=98.0, sma_w50=85.0)
    return {**base, **kw}


def test_metrics_values():
    r = compute_row(rec())
    assert r["daily_chg"] == pytest.approx(0.02)
    assert r["high_vs_prev_close"] == pytest.approx(0.03)
    assert r["low_vs_prev_close"] == pytest.approx(-0.01)
    assert r["candle"] == "Green"
    assert r["volume_ratio_50d"] == pytest.approx(2.0)
    assert r["capital_bias"] == pytest.approx(-0.025)       # negative bias on a green candle
    assert r["close_vs_sma_d10"] == pytest.approx(102 / 101 - 1)
    assert r["close_vs_sma_w50"] == pytest.approx(102 / 85 - 1)
    assert r["alignment"] == "Bullish"


def test_candle_and_alignment_variants():
    assert compute_row(rec(close=98.0))["candle"] == "Red"
    assert compute_row(rec(close=100.0))["candle"] == "Flat"
    assert compute_row(rec(sma_d10=90, sma_d20=95, sma_d50=99))["alignment"] == "Bearish"
    assert compute_row(rec(sma_d10=101, sma_d20=95, sma_d50=99))["alignment"] == "Mixed"


def test_missing_inputs_give_blanks_not_errors():
    r = compute_row(rec(prev_close=float("nan"), net_capital_flow_usd=None,
                        sma_d250=float("nan"), avg_volume_50d=0, sma_d10=None))
    assert r["daily_chg"] is None and r["high_vs_prev_close"] is None
    assert r["capital_bias"] is None and r["close_vs_sma_d250"] is None
    assert r["volume_ratio_50d"] is None and r["alignment"] is None
    assert r["candle"] == "Green"  # unaffected inputs still produce values


def test_rejects_old_schema():
    with pytest.raises(ValueError, match="prev_close"):
        transform_day(pd.DataFrame([{k: 1 for k in rec() if k != "prev_close"}]))


def test_monday_needs_no_other_file(tmp_path):
    """The example week's Monday file alone is enough for a full daily change."""
    rpt = tmp_path / "r.csv"
    assert main(["--csv-dir", str(CSV), "--report", str(rpt), "--date", "2026-11-09"]) == 0
    df = pd.read_csv(rpt)
    assert df["daily_chg"].notna().all() and set(df["date"]) == {"2026-11-09"}


def test_all_then_rerun_is_idempotent_and_ordered(tmp_path):
    rpt = tmp_path / "r.csv"
    assert main(["--csv-dir", str(CSV), "--report", str(rpt), "--all"]) == 0
    first = rpt.read_text()
    df = pd.read_csv(rpt)
    assert list(df.columns) == REPORT_COLUMNS and len(df) == 14 * 4
    assert df["date"].is_monotonic_increasing
    day_tickers = df[df["date"] == "2026-11-09"]["ticker"].tolist()
    assert all(df[df["date"] == d]["ticker"].tolist() == day_tickers for d in df["date"].unique())
    # re-running any day replaces it in place; the file is byte-identical
    assert main(["--csv-dir", str(CSV), "--report", str(rpt), "--date", "2026-11-10"]) == 0
    assert rpt.read_text() == first
    # --all again finds nothing to do
    assert main(["--csv-dir", str(CSV), "--report", str(rpt), "--all"]) == 0
    assert rpt.read_text() == first


def test_backfill_older_day_is_inserted_in_order(tmp_path):
    rpt = tmp_path / "r.csv"
    for d in ("2026-11-10", "2026-11-12"):
        main(["--csv-dir", str(CSV), "--report", str(rpt), "--date", d])
    main(["--csv-dir", str(CSV), "--report", str(rpt), "--date", "2026-11-11"])  # out of order
    df = pd.read_csv(rpt)
    assert df["date"].drop_duplicates().tolist() == ["2026-11-10", "2026-11-11", "2026-11-12"]
    assert df["date"].is_monotonic_increasing and len(df) == 42


def test_append_survives_missing_trailing_newline(tmp_path):
    rpt = tmp_path / "r.csv"
    main(["--csv-dir", str(CSV), "--report", str(rpt), "--date", "2026-11-09"])
    rpt.write_text(rpt.read_text().rstrip("\n"))  # e.g. saved by another tool
    main(["--csv-dir", str(CSV), "--report", str(rpt), "--date", "2026-11-10"])
    assert len(pd.read_csv(rpt)) == 28


def test_refuses_foreign_layout(tmp_path):
    rpt = tmp_path / "r.csv"
    rpt.write_text("date,ticker,whatever\n")
    new = transform_day(pd.DataFrame([rec()]))
    with pytest.raises(ValueError, match="column layout"):
        write_day(rpt, new)


def test_matches_independent_pandas_calc(tmp_path):
    rpt = tmp_path / "r.csv"
    main(["--csv-dir", str(CSV), "--report", str(rpt), "--all"])
    out = pd.read_csv(rpt)
    raw = pd.concat(pd.read_csv(p) for p in sorted(CSV.glob("market_snapshot_*.csv")))
    m = out.merge(raw, on=["date", "ticker"])
    assert ((m["daily_chg"] - (m["close"] / m["prev_close"] - 1)).abs() < 1e-6).all()
    assert ((m["close_vs_sma_w20"] - (m["close"] / m["sma_w20"] - 1)).abs().dropna() < 1e-6).all()
    cb = m["net_capital_flow_usd"] / m["turnover_usd"]
    assert ((m["capital_bias"] - cb).abs().dropna() < 1e-6).all()
    assert m.loc[m["ticker"] == "IBIT", "close_vs_sma_d250"].isna().all()   # young fund -> blank

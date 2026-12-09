from datetime import date
from pathlib import Path

import pytest
from openpyxl import load_workbook

from sectorscan.workbook import (DISPLAY, FIRST_ROW, RAW_LETTER, build_week, load_week,
                                 week_label, week_monday)

CSV = Path(__file__).parent.parent / "examples" / "csv"
MON = date(2026, 11, 9)


def test_week_helpers():
    assert week_monday("2026-W46") == MON
    assert week_monday(None, date(2026, 11, 12)) == MON
    assert week_label(MON) == "2026-W46"


def test_rows_grouped_by_ticker_then_date_ascending():
    df = load_week(CSV, MON)
    tickers = list(df["ticker"].drop_duplicates())
    # contiguous groups, CSV order preserved
    assert df["ticker"].tolist() == [t for t in tickers for _ in range(4)]
    assert df.groupby("ticker", sort=False)["date"].apply(lambda s: s.is_monotonic_increasing).all()


def test_build_is_idempotent_and_formula_driven(tmp_path):
    wbp = tmp_path / "v.xlsx"
    build_week(wbp, CSV, MON)
    build_week(wbp, CSV, MON)  # rebuild must not duplicate tabs or rows
    wb = load_workbook(wbp)
    assert wb.sheetnames == ["Guide", "2026-W46"]
    ws = wb["2026-W46"]
    assert ws.max_row == FIRST_ROW + 14 * 4 - 1
    chg = ws.cell(FIRST_ROW, 3).value
    assert chg.startswith("=IF(") and RAW_LETTER["close"] in chg and RAW_LETTER["prev_close"] in chg
    assert ws.freeze_panes == "C5"
    assert sum(len(r.rules) for r in ws.conditional_formatting) > 10


def test_older_week_tab_is_left_alone(tmp_path):
    wbp = tmp_path / "v.xlsx"
    build_week(wbp, CSV, MON)
    wb = load_workbook(wbp)
    wb.create_sheet("2026-W45").append(["keep me"])
    wb.save(wbp)
    build_week(wbp, CSV, MON)
    wb = load_workbook(wbp)
    assert wb["2026-W45"]["A1"].value == "keep me"
    assert len(DISPLAY) == 17

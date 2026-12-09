"""Build one Excel tab per ISO week from the daily CSVs.

Division of labour
  Python : read the week's CSVs, order rows (ticker in CSV order, then date ascending),
           write RAW values into the right-hand block.  No derived numbers are computed here.
  Excel  : every displayed metric is a formula over the RAW block of the same row, and all
           colouring is conditional formatting -> change a rule in Excel and it applies to
           every row, today's and future ones.

Why rebuild the week tab instead of appending rows?  Grouping by ticker means a new day's
row belongs in the MIDDLE of the sheet (after each ticker's previous day), so a plain
"append at the bottom" would break the ordering.  Rebuilding the current week's tab from the
immutable daily CSVs is idempotent and keeps order correct; earlier weeks' tabs are untouched.
"""
from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import pandas as pd
from openpyxl import Workbook, load_workbook
from openpyxl.formatting.rule import FormulaRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter as L

FONT = "Arial"
HEADER_ROW, FIRST_ROW, CF_LAST_ROW = 4, 5, 600  # CF covers spare rows below the data

GREEN = ("C6EFCE", "006100")  # (fill, font) = Excel's standard good / bad palette
RED = ("FFC7CE", "9C0006")
GREY = ("EDEDED", "595959")

# Raw block = CSV columns (except date/ticker), in CSV order.
RAW_COLS = [
    ("open", "Open", "0.00"), ("close", "Close", "0.00"), ("high", "High", "0.00"),
    ("low", "Low", "0.00"), ("prev_close", "Prev close", "0.00"),
    ("volume", "Volume", "#,##0"), ("avg_volume_50d", "Avg vol 50D", "#,##0"),
    ("net_capital_flow_usd", "Net flow ($)", "#,##0;-#,##0"),
    ("turnover_usd", "Turnover ($)", "#,##0"),
    ("sma_d10", "SMA 10D", "0.00"), ("sma_d20", "SMA 20D", "0.00"),
    ("sma_d50", "SMA 50D", "0.00"), ("sma_d120", "SMA 120D", "0.00"),
    ("sma_d250", "SMA 250D", "0.00"), ("sma_w10", "SMA 10W", "0.00"),
    ("sma_w20", "SMA 20W", "0.00"), ("sma_w50", "SMA 50W", "0.00"),
    ("notes", "Collector notes", "@"),
]

PCT = '+0.00%;-0.00%;0.00%'


def _ratio_minus_1(num: str, den: str) -> str:
    return (f'=IF(AND(ISNUMBER({{{num}}}),ISNUMBER({{{den}}}),{{{den}}}>0),'
            f'{{{num}}}/{{{den}}}-1,"")')


# (header, formula template or None for plain value, number format, width, colour rule)
#   colour rule: "sign" = green >0 / red <0 | "candle" = follows candle column | "text" = own text
DISPLAY = [
    ("Date", "@date", "ddd yyyy-mm-dd", 15, None),
    ("Ticker", "@ticker", "@", 9, None),
    ("Daily chg %", _ratio_minus_1("close", "prev_close"), PCT, 11, "sign"),
    ("High vs prev close", _ratio_minus_1("high", "prev_close"), PCT, 11, "sign"),
    ("Low vs prev close", _ratio_minus_1("low", "prev_close"), PCT, 11, "sign"),
    ("Candle", '=IF(AND(ISNUMBER({open}),ISNUMBER({close})),'
               'IF({close}>{open},"Green",IF({close}<{open},"Red","Flat")),"")', "@", 9, "candle_self"),
    ("Volume vs 50D avg", '=IF(AND(ISNUMBER({volume}),ISNUMBER({avg_volume_50d}),{avg_volume_50d}>0),'
                          '{volume}/{avg_volume_50d},"")', '0.00"x"', 11, "candle"),
    ("Capital bias (flow / turnover)",
     '=IF(AND(ISNUMBER({net_capital_flow_usd}),ISNUMBER({turnover_usd}),{turnover_usd}>0),'
     '{net_capital_flow_usd}/{turnover_usd},"")', PCT, 14, "candle"),
    *[(f"Close vs {n}", _ratio_minus_1("close", f"sma_{k}"), PCT, 9, "sign")
      for k, n in [("d10", "10D"), ("d20", "20D"), ("d50", "50D"), ("d120", "120D"),
                   ("d250", "250D"), ("w10", "10W"), ("w20", "20W"), ("w50", "50W")]],
    ("Alignment (10>20>50D)",
     '=IF(COUNT({sma_d10},{sma_d20},{sma_d50})<3,"",'
     'IF(AND({sma_d10}>{sma_d20},{sma_d20}>{sma_d50}),"Bullish",'
     'IF(AND({sma_d10}<{sma_d20},{sma_d20}<{sma_d50}),"Bearish","Mixed")))', "@", 13, "text"),
]
GROUPS = [  # (first display col idx 1-based, last, label)
    (3, 5, "Vs previous close"), (6, 6, "Candle"), (7, 8, "Volume & flow"),
    (9, 13, "Close vs daily SMA"), (14, 16, "Close vs weekly SMA"), (17, 17, "Trend"),
]
N_DISP = len(DISPLAY)
SPACER = N_DISP + 1
RAW_START = N_DISP + 2
RAW_LETTER = {key: L(RAW_START + i) for i, (key, _, _) in enumerate(RAW_COLS)}


# ---------------------------------------------------------------- data loading
def week_monday(week: str | None = None, any_date: date | None = None) -> date:
    if week:
        y, w = week.upper().split("-W")
        return date.fromisocalendar(int(y), int(w), 1)
    return any_date - timedelta(days=any_date.weekday())


def week_label(monday: date) -> str:
    y, w, _ = monday.isocalendar()
    return f"{y}-W{w:02d}"


def latest_csv_date(csv_dir: Path) -> date:
    dates = [date.fromisoformat(p.stem.removeprefix("market_snapshot_"))
             for p in Path(csv_dir).glob("market_snapshot_*.csv")]
    if not dates:
        raise FileNotFoundError(f"No market_snapshot_*.csv in {csv_dir}")
    return max(dates)


def load_week(csv_dir: Path, monday: date) -> pd.DataFrame:
    frames = []
    for i in range(7):
        p = Path(csv_dir) / f"market_snapshot_{monday + timedelta(days=i)}.csv"
        if p.exists():
            frames.append(pd.read_csv(p))
    if not frames:
        raise FileNotFoundError(f"No CSVs for week {week_label(monday)} in {csv_dir}")
    df = pd.concat(frames, ignore_index=True)
    df["date"] = pd.to_datetime(df["date"])
    # Ticker order = order of first appearance (earliest file first) = the order in tickers.txt.
    order = {t: i for i, t in enumerate(df.sort_values("date", kind="stable")["ticker"].unique())}
    df["_rank"] = df["ticker"].map(order)
    df = df.drop_duplicates(["date", "ticker"], keep="last")
    return df.sort_values(["_rank", "date"]).drop(columns="_rank").reset_index(drop=True)


# ---------------------------------------------------------------- sheet building
def _font(**kw):
    return Font(name=FONT, size=kw.pop("size", 10), **kw)


def _cf_fill(c):
    return PatternFill(start_color=c[0], end_color=c[0], fill_type="solid"), _font(color=c[1])


def _add_rule(ws, rng, formula, colours):
    fill, font = _cf_fill(colours)
    ws.conditional_formatting.add(rng, FormulaRule(formula=[formula], fill=fill, font=font))


def _apply_conditional_formatting(ws):
    candle_col = L(6)
    thin = Side(style="thin", color="7F7F7F")
    for idx, (_, _, _, _, rule) in enumerate(DISPLAY, start=1):
        c = L(idx)
        rng = f"{c}{FIRST_ROW}:{c}{CF_LAST_ROW}"
        r = FIRST_ROW
        if rule == "sign":
            _add_rule(ws, rng, f"AND(ISNUMBER({c}{r}),{c}{r}>0)", GREEN)
            _add_rule(ws, rng, f"AND(ISNUMBER({c}{r}),{c}{r}<0)", RED)
        elif rule in ("candle", "candle_self"):
            _add_rule(ws, rng, f'${candle_col}{r}="Green"', GREEN)
            _add_rule(ws, rng, f'${candle_col}{r}="Red"', RED)
        elif rule == "text":
            _add_rule(ws, rng, f'{c}{r}="Bullish"', GREEN)
            _add_rule(ws, rng, f'{c}{r}="Bearish"', RED)
            _add_rule(ws, rng, f'{c}{r}="Mixed"', GREY)
    # separator line above the first row of each ticker group
    ws.conditional_formatting.add(
        f"A{FIRST_ROW}:{L(N_DISP)}{CF_LAST_ROW}",
        FormulaRule(formula=[f'AND($B{FIRST_ROW}<>"",$B{FIRST_ROW}<>$B{FIRST_ROW - 1})'],
                    border=Border(top=thin)))


def _write_week_sheet(ws, df: pd.DataFrame, monday: date):
    friday = monday + timedelta(days=4)
    ws["A1"] = f"Week {week_label(monday)}  ({monday:%a %d %b} - {friday:%a %d %b %Y})"
    ws["A1"].font = _font(size=14, bold=True)
    ws["A2"] = ("Rebuilt by sectorscan.build from the daily CSVs - don't type in this tab. "
                "Left block = formulas + colour rules; right block (cols S+) = raw CSV values. "
                "See the Guide tab for definitions.")
    ws["A2"].font = _font(italic=True, color="595959")

    hdr_fill = PatternFill("solid", start_color="1F3864", end_color="1F3864")
    grp_fill = PatternFill("solid", start_color="2F5597", end_color="2F5597")
    raw_fill = PatternFill("solid", start_color="7F7F7F", end_color="7F7F7F")
    center = Alignment(horizontal="center", vertical="center", wrap_text=True)

    for c in (1, 2):  # keep the band continuous above Date / Ticker
        ws.cell(3, c).fill = grp_fill
    for a, b, label in GROUPS:
        ws.cell(3, a, label)
        if b > a:
            ws.merge_cells(start_row=3, start_column=a, end_row=3, end_column=b)
        for c in range(a, b + 1):
            ws.cell(3, c).fill, ws.cell(3, c).font, ws.cell(3, c).alignment = (
                grp_fill, _font(bold=True, color="FFFFFF"), center)
    ws.cell(3, RAW_START, "RAW VALUES FROM CSV (inputs to the formulas)")
    ws.merge_cells(start_row=3, start_column=RAW_START, end_row=3,
                   end_column=RAW_START + len(RAW_COLS) - 1)
    ws.cell(3, RAW_START).fill, ws.cell(3, RAW_START).font, ws.cell(3, RAW_START).alignment = (
        raw_fill, _font(bold=True, color="FFFFFF"), center)

    for i, (h, _, _, w, _) in enumerate(DISPLAY, start=1):
        c = ws.cell(HEADER_ROW, i, h)
        c.fill, c.font, c.alignment = hdr_fill, _font(bold=True, color="FFFFFF"), center
        ws.column_dimensions[L(i)].width = w
    for j, (_, h, _) in enumerate(RAW_COLS):
        c = ws.cell(HEADER_ROW, RAW_START + j, h)
        c.fill, c.font, c.alignment = raw_fill, _font(bold=True, color="FFFFFF"), center
        ws.column_dimensions[L(RAW_START + j)].width = 14 if h != "Collector notes" else 40
    ws.column_dimensions[L(SPACER)].width = 3
    ws.row_dimensions[HEADER_ROW].height = 42

    for n, rec in enumerate(df.to_dict("records")):
        r = FIRST_ROW + n
        refs = {k: f"{RAW_LETTER[k]}{r}" for k in RAW_LETTER}
        for i, (_, tmpl, fmt, _, _) in enumerate(DISPLAY, start=1):
            if tmpl == "@date":
                v = rec["date"].to_pydatetime().date()
            elif tmpl == "@ticker":
                v = rec["ticker"]
            else:
                v = tmpl.format(**refs)
            cell = ws.cell(r, i, v)
            cell.number_format, cell.font = fmt, _font(bold=(tmpl == "@ticker"))
            cell.alignment = Alignment(horizontal="center")
        for j, (key, _, fmt) in enumerate(RAW_COLS):
            val = rec.get(key)
            cell = ws.cell(r, RAW_START + j, None if pd.isna(val) else val)
            cell.number_format = fmt
            cell.font = _font(color="0000FF")  # blue = hard-coded input

    _apply_conditional_formatting(ws)
    ws.freeze_panes = ws.cell(FIRST_ROW, 3)
    ws.sheet_view.zoomScale = 90
    ws.column_dimensions.group(L(RAW_START), L(RAW_START + len(RAW_COLS) - 1), hidden=True)
    ws.sheet_properties.outlinePr.summaryRight = False


GUIDE = [
    ("Sheet layout", ""),
    ("One tab per ISO week", "Tab name = ISO year-week (e.g. 2026-W46, Monday start). Rows are grouped by "
                             "ticker in CSV order, dates ascending inside each group."),
    ("Left block", "Formulas + conditional formatting. Safe to restyle via Home > Conditional Formatting."),
    ("Right block (hidden)", "Raw CSV values (blue = hard-coded input). Click the [+] above column R to show."),
    ("", ""),
    ("Definitions", ""),
    ("Daily chg %", "Close / previous close - 1. Green > 0, red < 0."),
    ("High / Low vs prev close", "Intraday high (low) / previous close - 1. Same colours as daily chg."),
    ("Candle", "Green if close > open, Red if close < open, Flat if equal (no colour rule for Flat)."),
    ("Volume vs 50D avg", "Today's volume / average volume of the 50 sessions BEFORE today. "
                          "Coloured by candle."),
    ("Capital bias", "Net capital flow ($) / turnover ($). Order-flow measure from Futu, not ETF "
                     "creations/redemptions. Coloured by candle (so a red bias on a green candle "
                     "shows as green - compare the sign yourself)."),
    ("Close vs SMA", "Close / SMA - 1 for 10/20/50/120/250 day and 10/20/50 week SMAs."),
    ("Alignment", "Bullish if SMA10D > SMA20D > SMA50D; Bearish if SMA10D < SMA20D < SMA50D; else Mixed."),
    ("", ""),
    ("Assumptions", ""),
    ("Blank cells", "A formula shows blank when an input is missing or a denominator is 0 "
                    "(e.g. a young ETF without 250 days of history)."),
    ("Rebuilds", "Re-running the build for a week deletes and recreates that tab. Put your own "
                 "notes in a separate tab."),
]


def _write_guide(wb: Workbook):
    if "Guide" in wb.sheetnames:
        del wb["Guide"]
    ws = wb.create_sheet("Guide", 0)
    ws.column_dimensions["A"].width = 28
    ws.column_dimensions["B"].width = 110
    ws["A1"], ws["A1"].font = "sectorscan weekly view", _font(size=14, bold=True)
    for i, (a, b) in enumerate(GUIDE, start=3):
        ws.cell(i, 1, a).font = _font(bold=True)
        c = ws.cell(i, 2, b)
        c.font, c.alignment = _font(), Alignment(wrap_text=True, vertical="top")
        ws.cell(i, 1).alignment = Alignment(vertical="top")


def build_week(workbook_path: str | Path, csv_dir: str | Path, monday: date) -> Path:
    path = Path(workbook_path)
    df = load_week(Path(csv_dir), monday)
    if path.exists():
        wb = load_workbook(path)
    else:
        wb = Workbook()
        wb.remove(wb.active)
    name = week_label(monday)
    idx = wb.sheetnames.index(name) if name in wb.sheetnames else None
    if idx is not None:
        del wb[name]
    _write_guide(wb)
    # newest weeks first, right after the Guide tab
    ws = wb.create_sheet(name, idx if idx is not None else 1)
    _write_week_sheet(ws, df, monday)
    wb.active = wb.sheetnames.index(name)
    wb.calculation.fullCalcOnLoad = True  # Excel computes the formulas when the file opens
    path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(path)
    return path

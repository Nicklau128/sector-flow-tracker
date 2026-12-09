"""python -m sectorscan.build [--week 2026-W46 | --date 2026-11-12]"""
from __future__ import annotations

import argparse
import logging
import sys
from datetime import date

from sectorscan.workbook import build_week, latest_csv_date, week_label, week_monday


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="sectorscan.build",
                                description="Build/refresh the weekly Excel tab from daily CSVs")
    p.add_argument("--csv-dir", default="output")
    p.add_argument("--workbook", default="output/market_view.xlsx")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--week", help="ISO week, e.g. 2026-W46")
    g.add_argument("--date", type=date.fromisoformat, help="Any date inside the wanted week")
    a = p.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(message)s")
    try:
        monday = week_monday(a.week, a.date or (None if a.week else latest_csv_date(a.csv_dir)))
        path = build_week(a.workbook, a.csv_dir, monday)
    except Exception as e:  # noqa: BLE001
        logging.error("Fatal: %s", e)
        return 2
    logging.info("Updated tab %s in %s", week_label(monday), path)
    return 0


if __name__ == "__main__":
    sys.exit(main())

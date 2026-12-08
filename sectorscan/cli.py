from __future__ import annotations

import argparse
import logging
import sys
from datetime import date

from sectorscan.config import load_settings
from sectorscan.futu_client import FutuGateway
from sectorscan.output import write_csv
from sectorscan.pipeline import collect
from sectorscan.tickers import load_tickers, parse_tickers


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="sectorscan",
                                description="Daily ETF snapshot from Futu OpenAPI -> CSV")
    p.add_argument("--date", type=date.fromisoformat, metavar="YYYY-MM-DD",
                   help="Backfill a past US session. Default: latest completed session.")
    p.add_argument("--tickers-file", help="Ticker list file (default from config.toml)")
    p.add_argument("--symbols", help="Comma-separated tickers; overrides the file")
    p.add_argument("--out-dir", help="Output directory (default from config.toml)")
    p.add_argument("--config", default="config.toml")
    p.add_argument("--autype", choices=["qfq", "none"])
    p.add_argument("--host")
    p.add_argument("--port", type=int)
    p.add_argument("-v", "--verbose", action="store_true")
    return p


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)-7s %(message)s")
    cfg = load_settings(args.config)
    for attr in ("host", "port", "autype"):
        if getattr(args, attr) is not None:
            setattr(cfg, attr, getattr(args, attr))
    out_dir = args.out_dir or cfg.output_dir

    try:
        tickers = (parse_tickers([args.symbols]) if args.symbols
                   else load_tickers(args.tickers_file or cfg.tickers_file))
        if not tickers:
            raise ValueError("No tickers given")
        with FutuGateway(cfg.host, cfg.port, cfg.rate_limit_safety, cfg.max_retries) as gw:
            target, rows, failures = collect(gw, tickers, args.date, cfg)
    except Exception as e:  # noqa: BLE001
        logging.error("Fatal: %s", e)
        return 2

    path = write_csv(rows, out_dir, target)
    logging.info("Wrote %s (%d rows, %d with errors)", path, len(rows), failures)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())

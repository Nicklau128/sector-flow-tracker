"""Ticker list parsing."""
from __future__ import annotations

import re
from pathlib import Path

_VALID = re.compile(r"^[A-Z0-9][A-Z0-9.\-]*$")


def normalize(symbol: str) -> str:
    sym = symbol.strip().upper()
    if sym.startswith("US."):
        sym = sym[3:]
    if not _VALID.match(sym):
        raise ValueError(f"Invalid ticker: {symbol!r}")
    return sym


def parse_tickers(lines) -> list[str]:
    out: list[str] = []
    for line in lines:
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        for part in re.split(r"[,\s]+", line):
            if part:
                sym = normalize(part)
                if sym not in out:
                    out.append(sym)
    return out


def load_tickers(file: str | Path) -> list[str]:
    return parse_tickers(Path(file).read_text().splitlines())


def futu_code(ticker: str) -> str:
    return f"US.{ticker}"

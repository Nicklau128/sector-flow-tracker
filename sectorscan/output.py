from __future__ import annotations

from datetime import date
from pathlib import Path

import pandas as pd

COLUMNS = [
    "date", "ticker",
    # 1. price
    "open", "close", "high", "low", "prev_close",
    # 2. volume
    "volume", "avg_volume_50d",
    # 3. flow & turnover
    "net_capital_flow_usd", "turnover_usd",
    # 4. daily SMAs
    "sma_d10", "sma_d20", "sma_d50", "sma_d120", "sma_d250",
    # 5. weekly SMAs
    "sma_w10", "sma_w20", "sma_w50",
    # metadata
    "notes",
]


def write_csv(rows: list[dict], out_dir: str | Path, target: date) -> Path:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"market_snapshot_{target.isoformat()}.csv"  # re-running a date overwrites it
    df = pd.DataFrame(rows).reindex(columns=COLUMNS)
    df.to_csv(path, index=False)
    return path

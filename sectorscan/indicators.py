"""Pure functions: all derived metrics come from ONE daily-bar DataFrame per ticker.

Why one request per ticker is enough
  * daily SMAs        -> rolling mean of daily closes
  * 50d avg volume    -> rolling mean of the same bars' volume (Futu has no ready-made field)
  * weekly SMAs       -> daily closes resampled to week-ending-Friday; the last (possibly
                         partial) week uses the target day's close, like a live weekly bar.
"""
from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd

DAILY_WINDOWS = (10, 20, 50, 120, 250)
WEEKLY_WINDOWS = (10, 20, 50)
AVG_VOLUME_WINDOW = 50


class MissingBarError(ValueError):
    pass


def _sma_last(series: pd.Series, window: int) -> float:
    return float(series.iloc[-window:].mean()) if len(series) >= window else np.nan


def compute_metrics(bars: pd.DataFrame, target: date,
                    include_target_in_avg_volume: bool = False) -> dict[str, float]:
    bars = bars.loc[bars.index <= pd.Timestamp(target)]  # as-of slice -> backfill works
    if bars.empty or bars.index[-1].date() != target:
        last = bars.index[-1].date() if not bars.empty else "none"
        raise MissingBarError(f"no daily bar for {target} (latest available: {last})")

    today = bars.iloc[-1]
    m: dict[str, float] = {
        "open": float(today["open"]), "high": float(today["high"]),
        "low": float(today["low"]), "close": float(today["close"]),
        "volume": float(today["volume"]),
        "turnover_usd": float(today["turnover"]),
        # Previous session's close from the SAME response -> same adjustment basis as today's close.
        "prev_close": float(bars["close"].iloc[-2]) if len(bars) >= 2 else np.nan,
    }

    vol = bars["volume"] if include_target_in_avg_volume else bars["volume"].iloc[:-1]
    m["avg_volume_50d"] = _sma_last(vol, AVG_VOLUME_WINDOW)

    closes = bars["close"]
    for w in DAILY_WINDOWS:
        m[f"sma_d{w}"] = _sma_last(closes, w)

    weekly = closes.resample("W-FRI").last().dropna()
    for w in WEEKLY_WINDOWS:
        m[f"sma_w{w}"] = _sma_last(weekly, w)
    return m

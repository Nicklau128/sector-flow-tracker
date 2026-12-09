from __future__ import annotations

import logging
from datetime import date, timedelta

from sectorscan.config import Settings
from sectorscan.indicators import compute_metrics
from sectorscan.tickers import futu_code
from sectorscan.tradingday import resolve_target_date

log = logging.getLogger(__name__)


def collect(gw, tickers: list[str], requested: date | None, cfg: Settings
            ) -> tuple[date, list[dict], int]:
    """Returns (target_date, rows, number_of_tickers_with_errors)."""
    target = resolve_target_date(gw, requested)
    n = len(tickers)
    per_window = int(30 * cfg.rate_limit_safety)
    log.info("Target session: %s | %d tickers | ~%d API calls (flow limit %d/30s -> >= %ds)",
             target, n, 1 + 2 * n, per_window, (n // per_window) * 30)

    quota = gw.history_quota()
    if quota:
        log.info("History-kline quota: used=%s remaining=%s", *quota)
        if quota[1] < n:
            log.warning("Remaining history quota (%s) < tickers (%d); some may fail", quota[1], n)

    start = target - timedelta(days=cfg.lookback_days)
    rows, failures = [], 0
    for t in tickers:
        code = futu_code(t)
        row: dict = {"date": target.isoformat(), "ticker": t}
        notes: list[str] = []
        try:
            bars = gw.daily_bars(code, start, target, cfg.autype)
            row.update(compute_metrics(bars, target, cfg.include_target_day_in_avg_volume))
        except Exception as e:  # noqa: BLE001
            notes.append(f"price/indicators: {e}")
        try:
            flow = gw.capital_flow_day(code, target)
            row["net_capital_flow_usd"] = flow
            if flow is None:
                notes.append("capital flow unavailable for date")
        except Exception as e:  # noqa: BLE001
            notes.append(f"capital flow: {e}")
        if notes:
            failures += 1
        row["notes"] = "; ".join(notes)
        rows.append(row)
        log.info("%-6s %s", t, "OK" if not notes else notes)
    return target, rows, failures

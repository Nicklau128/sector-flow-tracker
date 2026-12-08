from __future__ import annotations

import logging
from datetime import date, datetime, timedelta

from sectorscan.config import Settings
from sectorscan.indicators import compute_metrics
from sectorscan.tickers import futu_code
from sectorscan.tradingday import ET, resolve_target_date

log = logging.getLogger(__name__)


def collect(gw, tickers: list[str], requested: date | None, cfg: Settings
            ) -> tuple[date, list[dict], int]:
    """Returns (target_date, rows, number_of_tickers_with_errors)."""
    target = resolve_target_date(gw, requested)
    n = len(tickers)
    log.info("Target session: %s | %d tickers | ~%d API calls (flow limit ~%d/30s -> >= %ds)",
             target, n, 1 + 2 * n, int(30 * cfg.rate_limit_safety),
             max(0, (n // int(30 * cfg.rate_limit_safety))) * 30)

    quota = gw.history_quota()
    if quota:
        log.info("History-kline quota: used=%s remaining=%s", *quota)
        if quota[1] < n:
            log.warning("Remaining history quota (%s) < tickers (%d); some may fail", quota[1], n)

    codes = [futu_code(t) for t in tickers]
    # try:
    #     aum = gw.snapshot_aum(codes)
    # except Exception as e:  # noqa: BLE001  AUM is optional; don't lose the whole run
    #     log.error("Snapshot (AUM) failed: %s", e)
    #     aum = {}
    # aum_asof = datetime.now(ET).date()

    start = target - timedelta(days=cfg.lookback_days)
    rows, failures = [], 0
    for t, code in zip(tickers, codes):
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

        # a = aum.get(code)
        # row["aum_usd"] = a
        # row["aum_asof"] = aum_asof.isoformat() if a is not None else None
        # if a is None:
        #     notes.append("aum unavailable")
        # elif aum_asof != target:
        #     notes.append("aum is current value, not as-of target date")

        # Any row with real problems (not just the AUM-staleness note) counts as a failure.
        if any(n_.startswith(("price", "capital flow")) for n_ in notes):
            failures += 1
        row["notes"] = "; ".join(notes)
        rows.append(row)
        log.info("%-6s %s", t, "OK" if not notes else notes)
    return target, rows, failures

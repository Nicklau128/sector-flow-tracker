"""Resolve which US session to report on."""
from __future__ import annotations

import logging
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")
# Daily bar / flow data are final shortly after the 16:00 ET close.
DATA_READY = time(16, 20)
log = logging.getLogger(__name__)


def resolve_target_date(gw, requested: date | None, now: datetime | None = None) -> date:
    now = now or datetime.now(ET)
    today = now.date()
    if requested:
        if requested > today:
            raise ValueError(f"{requested} is in the future")
        if requested not in gw.trading_days(requested, requested):
            raise ValueError(f"{requested} is not a US trading day")
        if requested == today and now.time() < DATA_READY:
            log.warning("US session for %s may not be finished; data may be partial", requested)
        return requested

    days = gw.trading_days(today - timedelta(days=14), today)
    if not days:
        raise ValueError("No US trading days found in the last 14 days")
    latest = days[-1]
    if latest == today and now.time() < DATA_READY:
        if len(days) < 2:
            raise ValueError("No completed trading day found")
        latest = days[-2]  # today's session isn't final yet -> use the previous one
    return latest

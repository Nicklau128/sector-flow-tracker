from datetime import date, datetime

import pytest

from sectorscan.ratelimit import SlidingWindowLimiter
from sectorscan.tickers import parse_tickers
from sectorscan.tradingday import ET, resolve_target_date


def test_parse_tickers():
    assert parse_tickers(["xlk # tech", "US.XLF, GLD", "", "XLK"]) == ["XLK", "XLF", "GLD"]
    with pytest.raises(ValueError):
        parse_tickers(["bad ticker!"])


def test_limiter_blocks_after_max_calls():
    t = [0.0]
    slept = []

    def sleep(s):
        slept.append(s)
        t[0] += s

    lim = SlidingWindowLimiter(3, 30.0, clock=lambda: t[0], sleep=sleep)
    for _ in range(3):
        lim.acquire()
    assert slept == []
    lim.acquire()  # 4th call must wait for the window to roll
    assert slept and 29.9 < sum(slept) < 31


class FakeCal:
    def __init__(self, days):
        self.days = days

    def trading_days(self, s, e):
        return [d for d in self.days if s <= d <= e]


DAYS = [date(2026, 11, 3), date(2026, 11, 4), date(2026, 11, 5), date(2026, 11, 6)]


def test_default_date_before_data_ready_uses_previous_day():
    now = datetime(2026, 11, 6, 10, 0, tzinfo=ET)
    assert resolve_target_date(FakeCal(DAYS), None, now) == date(2026, 11, 5)


def test_default_date_after_close_uses_today():
    now = datetime(2026, 11, 6, 17, 0, tzinfo=ET)
    assert resolve_target_date(FakeCal(DAYS), None, now) == date(2026, 11, 6)


def test_weekend_run_uses_friday():
    now = datetime(2026, 11, 8, 12, 0, tzinfo=ET)  # Sunday
    assert resolve_target_date(FakeCal(DAYS), None, now) == date(2026, 11, 6)


def test_backfill_rejects_non_trading_day():
    now = datetime(2026, 11, 8, 12, 0, tzinfo=ET)
    with pytest.raises(ValueError):
        resolve_target_date(FakeCal(DAYS), date(2026, 11, 7), now)

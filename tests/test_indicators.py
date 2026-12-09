from datetime import date

import numpy as np
import pandas as pd
import pytest

from sectorscan.indicators import MissingBarError, compute_metrics


def make_bars(n=300, end="2026-11-06"):
    idx = pd.bdate_range(end=end, periods=n)
    close = pd.Series(np.arange(1, n + 1, dtype=float), index=idx)  # 1,2,3...n
    return pd.DataFrame({"open": close - 0.5, "high": close + 1, "low": close - 1,
                         "close": close, "volume": close * 1000,
                         "turnover": close * 5000}, index=idx)


def test_daily_sma_and_ohlcv():
    bars = make_bars()
    m = compute_metrics(bars, date(2026, 11, 6))
    assert m["close"] == 300 and m["open"] == 299.5 and m["high"] == 301 and m["low"] == 299
    assert m["turnover_usd"] == 300 * 5000 and m["prev_close"] == 299
    assert m["sma_d10"] == pytest.approx(np.mean(range(291, 301)))
    assert m["sma_d250"] == pytest.approx(np.mean(range(51, 301)))


def test_avg_volume_excludes_target_by_default():
    bars = make_bars()
    ex = compute_metrics(bars, date(2026, 11, 6))["avg_volume_50d"]
    inc = compute_metrics(bars, date(2026, 11, 6), include_target_in_avg_volume=True)["avg_volume_50d"]
    assert ex == pytest.approx(np.mean(range(250, 300)) * 1000)
    assert inc == pytest.approx(np.mean(range(251, 301)) * 1000)


def test_weekly_sma_matches_manual_grouping():
    bars = make_bars()
    m = compute_metrics(bars, date(2026, 11, 6))
    wk = bars["close"].groupby(bars.index.to_period("W-FRI")).last()
    for w in (10, 20, 50):
        assert m[f"sma_w{w}"] == pytest.approx(wk.iloc[-w:].mean())


def test_partial_current_week_uses_target_close():
    bars = make_bars(end="2026-11-04")  # Wednesday: week in progress
    m = compute_metrics(bars, date(2026, 11, 4))
    wk = bars["close"].groupby(bars.index.to_period("W-FRI")).last()
    assert wk.iloc[-1] == 300 and m["sma_w10"] == pytest.approx(wk.iloc[-10:].mean())


def test_backfill_ignores_later_bars():
    bars = make_bars()
    m = compute_metrics(bars, date(2026, 10, 30))
    assert m["close"] == bars.loc["2026-10-30", "close"]


def test_insufficient_history_gives_nan():
    m = compute_metrics(make_bars(n=40), date(2026, 11, 6))
    assert np.isnan(m["sma_d50"]) and np.isnan(m["sma_w50"]) and not np.isnan(m["sma_d20"])


def test_missing_target_bar_raises():
    with pytest.raises(MissingBarError):
        compute_metrics(make_bars(), date(2026, 11, 7))  # Saturday

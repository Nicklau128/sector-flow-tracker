"""Thin wrapper over futu.OpenQuoteContext: per-endpoint rate limits + retries.

Request budget per run with N tickers:
    1 x request_trading_days   (limit 30 / 30s)
    1 x get_market_snapshot    (limit 60 / 30s, up to 400 codes per call -> AUM for ALL tickers)
    N x request_history_kline  (limit 60 / 30s, one ~300-bar page per ticker)
    N x get_capital_flow       (limit 30 / 30s)  <- the bottleneck
"""
from __future__ import annotations

import logging
import re
import time
from datetime import date, datetime, timedelta

import pandas as pd
from futu import RET_OK, AuType, KLType, OpenQuoteContext, PeriodType, TradeDateMarket

from sectorscan.ratelimit import SlidingWindowLimiter

log = logging.getLogger(__name__)

_RATE_MSG = re.compile(r"freq|limit|too many|busy", re.I)


class FutuError(RuntimeError):
    pass


class FutuGateway:
    def __init__(self, host="127.0.0.1", port=11111, safety=0.9, max_retries=3):
        def lim(n):  # documented limit per 30s -> safe limit
            return SlidingWindowLimiter(max(1, int(n * safety)), 30.0)

        self._limiters = {
            "trading_days": lim(30),
            # "snapshot": lim(60),
            "kline": lim(60),
            "capital_flow": lim(30),
        }
        self._max_retries = max_retries
        self._host, self._port = host, port
        self._ctx: OpenQuoteContext | None = None

    # -- lifecycle ---------------------------------------------------------
    def __enter__(self):
        self._ctx = OpenQuoteContext(host=self._host, port=self._port)
        return self

    def __exit__(self, *exc):
        if self._ctx:
            self._ctx.close()  # release the OpenD connection slot
        return False

    # -- internals ---------------------------------------------------------
    def _call(self, kind: str, fn, *args, limited: bool = True, **kwargs):
        """Returns everything after `ret` (e.g. (data,) or (data, page_key))."""
        for attempt in range(self._max_retries + 1):
            if limited:
                self._limiters[kind].acquire()
            result = fn(*args, **kwargs)
            if result[0] == RET_OK:
                return result[1:]
            msg = str(result[1])
            if _RATE_MSG.search(msg) and attempt < self._max_retries:
                wait = 5 * 2 ** attempt
                log.warning("%s rate-limited (%s); retrying in %ss", kind, msg, wait)
                time.sleep(wait)
                continue
            raise FutuError(f"{kind}: {msg}")
        raise FutuError(f"{kind}: retries exhausted")

    # -- API ---------------------------------------------------------------
    def trading_days(self, start: date, end: date) -> list[date]:
        (data,) = self._call("trading_days", self._ctx.request_trading_days,
                             market=TradeDateMarket.US, start=str(start), end=str(end))
        if isinstance(data, pd.DataFrame):
            data = data.to_dict("records")
        return sorted(datetime.strptime(d["time"][:10], "%Y-%m-%d").date() for d in data)

    def daily_bars(self, ticker_code: str, start: date, end: date,
                   autype: str = "qfq") -> pd.DataFrame:
        au = AuType.QFQ if autype.lower() == "qfq" else AuType.NONE
        frames, key, first = [], None, True
        while first or key is not None:
            # Only the FIRST page of a paged request counts against the rate limit.
            data, key = self._call(
                "kline", self._ctx.request_history_kline, ticker_code,
                start=str(start), end=str(end), ktype=KLType.K_DAY, autype=au,
                max_count=1000, page_req_key=key, limited=first)
            frames.append(data)
            first = False
        df = pd.concat(frames, ignore_index=True)
        df.index = pd.to_datetime(df["time_key"]).dt.normalize()
        return df[["open", "high", "low", "close", "volume", "turnover"]].sort_index()

    def capital_flow_day(self, ticker_code: str, day: date) -> float | None:
        """Net inflow (USD) for one session. Futu only keeps ~1 year of daily flow."""
        (data,) = self._call(
            "capital_flow", self._ctx.get_capital_flow, ticker_code,
            period_type=PeriodType.DAY,
            start=str(day - timedelta(days=7)), end=str(day))
        if data.empty:
            return None
        days = pd.to_datetime(data["capital_flow_item_time"]).dt.date
        row = data[days == day]
        return float(row["in_flow"].iloc[0]) if not row.empty else None

    # def snapshot_aum(self, ticker_codes: list[str]) -> dict[str, float | None]:
    #     """AUM is point-in-time only (no history in the API). One call per 400 codes."""
    #     out: dict[str, float | None] = {}
    #     for i in range(0, len(ticker_codes), 400):
    #         chunk = ticker_codes[i:i + 400]
    #         (data,) = self._call("snapshot", self._ctx.get_market_snapshot, chunk)
    #         for _, r in data.iterrows():
    #             ok = bool(r.get("trust_valid")) and float(r.get("trust_aum") or 0) > 0
    #             out[r["code"]] = float(r["trust_aum"]) if ok else None
    #     return out

    def history_quota(self) -> tuple[int, int] | None:
        """(used, remaining) historical-kline quota; informational, never fatal."""
        try:
            ret, data = self._ctx.get_history_kl_quota()
            return (data[0], data[1]) if ret == RET_OK else None
        except Exception:  # noqa: BLE001
            return None

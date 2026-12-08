"""Sliding-window rate limiter (Futu limits are 'N requests per 30 seconds')."""
from __future__ import annotations

import time
from collections import deque
from threading import Lock


class SlidingWindowLimiter:
    def __init__(self, max_calls: int, period: float = 30.0,
                 clock=time.monotonic, sleep=time.sleep):
        if max_calls < 1:
            raise ValueError("max_calls must be >= 1")
        self.max_calls, self.period = max_calls, period
        self._clock, self._sleep = clock, sleep
        self._calls: deque[float] = deque()
        self._lock = Lock()

    def acquire(self) -> None:
        with self._lock:
            while True:
                now = self._clock()
                while self._calls and now - self._calls[0] >= self.period:
                    self._calls.popleft()
                if len(self._calls) < self.max_calls:
                    self._calls.append(now)
                    return
                self._sleep(self.period - (now - self._calls[0]) + 0.05)

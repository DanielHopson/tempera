"""Rate of temperature change from recent samples. Pure."""
from __future__ import annotations

from collections import deque
from datetime import datetime, timedelta


class SlopeTracker:
    """Least-squares slope (degrees per hour) over a short trailing window."""

    def __init__(self, window_min: float = 20.0, min_samples: int = 3, min_span_min: float = 8.0) -> None:
        self.window = timedelta(minutes=window_min)
        self.min_samples = min_samples
        self.min_span = timedelta(minutes=min_span_min)
        self._s: deque[tuple[datetime, float]] = deque()

    def add(self, ts: datetime, temp: float | None) -> None:
        if temp is None:
            return
        if self._s and self._s[-1][0] == ts:
            self._s[-1] = (ts, temp)
        else:
            self._s.append((ts, temp))
        while self._s and ts - self._s[0][0] > self.window:
            self._s.popleft()

    def slope_per_hour(self) -> float | None:
        if len(self._s) < self.min_samples or self._s[-1][0] - self._s[0][0] < self.min_span:
            return None
        t0 = self._s[0][0]
        xs = [(t - t0).total_seconds() / 3600.0 for t, _ in self._s]
        ys = [v for _, v in self._s]
        n = len(xs)
        mx, my = sum(xs) / n, sum(ys) / n
        den = sum((x - mx) ** 2 for x in xs)
        if den == 0:
            return None
        return sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / den

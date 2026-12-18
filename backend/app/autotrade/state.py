"""In-memory price history and guard trip state of one market. No I/O; time is passed in (seconds)."""

from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass, field

from app.autotrade.config import AutoTradeConfig

SIDES = ("UP", "DOWN")
STEP = 0.5
EPS = 1e-9


class Samples:
    """(time, ask, bid) history of one side: three parallel lists and a start index.

    Time only grows, so a window is found with bisect instead of walking every book event (a busy market
    sends hundreds per second, and every event used to walk the whole 30+ s history several times).
    Reads like a list for [0] / [-1] / len() / iteration, which is all the callers use.
    """

    __slots__ = ("times", "asks", "bids", "head")

    def __init__(self) -> None:
        self.times: list[float] = []
        self.asks: list[float] = []
        self.bids: list[float | None] = []
        self.head = 0  # first live sample; older ones are dropped lazily

    def append(self, row: tuple[float, float, float | None]) -> None:
        self.times.append(row[0])
        self.asks.append(row[1])
        self.bids.append(row[2])

    def __len__(self) -> int:
        return len(self.times) - self.head

    def __bool__(self) -> bool:
        return len(self.times) > self.head

    def __getitem__(self, index: int) -> tuple[float, float, float | None]:
        size = len(self)
        if index < 0:
            index += size
        if not 0 <= index < size:
            raise IndexError("sample index out of range")
        j = self.head + index
        return self.times[j], self.asks[j], self.bids[j]

    def __iter__(self):
        for j in range(self.head, len(self.times)):
            yield self.times[j], self.asks[j], self.bids[j]

    def trim(self, cutoff: float) -> None:
        """Drop leading samples while the NEXT one is older than cutoff (the last older one stays: it is the price in force)."""
        times, head, end = self.times, self.head, len(self.times)
        while end - head > 1 and times[head + 1] < cutoff:
            head += 1
        self.head = head
        if head >= 2048 and head * 2 >= end:  # give the memory back now and then, not on every event
            del self.times[:head], self.asks[:head], self.bids[:head]
            self.head = 0


@dataclass
class SideState:
    samples: Samples = field(default_factory=Samples)  # (t, ask, bid)
    crash_until: float = 0.0
    jump_until: float = 0.0
    last_veto: float | None = None

    def _bounds(self, now: float, seconds: float) -> tuple[int, int]:
        """[start, end) of the window ending at now: the samples inside it plus the last earlier one."""
        times, lo = self.samples.times, self.samples.head
        end = bisect_right(times, now + EPS, lo)  # samples at or before now
        if end == lo:
            return lo, lo
        start = bisect_right(times, now - seconds + EPS, lo, end) - 1  # last sample at or before the window start
        return (start if start >= lo else lo), end

    def asks(self, now: float, seconds: float) -> list[tuple[float, float]]:
        """(t, ask) inside the window, plus the last earlier sample (the price in force when it began)."""
        start, end = self._bounds(now, seconds)
        return list(zip(self.samples.times[start:end], self.samples.asks[start:end]))

    def max_ask(self, now: float, seconds: float) -> float | None:
        start, end = self._bounds(now, seconds)
        return max(self.samples.asks[start:end]) if end > start else None

    def last_at_or_above(self, now: float, seconds: float, level: float) -> float | None:
        """Time of the newest sample in the window whose ask is at or above level, else None."""
        start, end = self._bounds(now, seconds)
        asks = self.samples.asks
        if end <= start or max(asks[start:end]) < level:
            return None
        for j in range(end - 1, start - 1, -1):
            if asks[j] >= level:
                return self.samples.times[j]
        return None

    def grid(self, now: float, seconds: float) -> list[float]:
        """Asks on a fixed 0.5 s grid (forward filled), so the number of book events does not matter."""
        start, end = self._bounds(now, seconds)
        if end <= start:
            return []
        times, asks = self.samples.times, self.samples.asks
        first = times[start]
        out: list[float] = []
        for k in range(int(seconds / STEP), -1, -1):
            t = now - k * STEP
            if t < first - EPS:
                continue
            j = bisect_right(times, t + EPS, start, end) - 1
            out.append(asks[j if j >= start else start])
        return out


def jump_detected(side: SideState, now: float, cfg: AutoTradeConfig) -> bool:
    """A sudden drop that is large compared with the ask's own recent 0.5 s moves (median = robust)."""
    recent = side.asks(now, cfg.jump_lookback_seconds)
    if len(recent) < 2:
        return False
    drop = max(a for _, a in recent) - recent[-1][1]
    if drop < cfg.jump_min_move - EPS:
        return False
    before = side.grid(now - cfg.jump_lookback_seconds, 30.0)
    changes = sorted(abs(b - a) for a, b in zip(before, before[1:]))
    typical = changes[len(changes) // 2] if changes else 0.0
    return drop >= cfg.jump_z * typical - EPS


class MarketState:
    def __init__(self) -> None:
        self.market_id: str | None = None
        self.sides = {s: SideState() for s in SIDES}

    def reset(self, market_id: str) -> None:
        if market_id != self.market_id:
            self.market_id = market_id
            self.sides = {s: SideState() for s in SIDES}

    def observe(self, side: str, now: float, ask: float | None, bid: float | None, cfg: AutoTradeConfig) -> None:
        """Record one book sample and trip the crash / jump cooldowns. Call for the whole market."""
        if ask is None:
            return
        state = self.sides[side]
        state.samples.append((now, round(ask, 4), bid))
        keep = max(cfg.flip_lookback_seconds, cfg.jump_lookback_seconds + 30, cfg.crash_lookback_seconds,
                   cfg.chop_window_seconds, cfg.min_history_seconds, cfg.calm_seconds) + 2
        state.samples.trim(now - keep)
        high = state.max_ask(now, cfg.crash_lookback_seconds)
        if cfg.crash_guard_enabled and high is not None and high - ask >= cfg.crash_drop - EPS:
            state.crash_until = now + cfg.crash_cooldown_seconds
        if cfg.jump_guard_enabled and jump_detected(state, now, cfg):
            state.jump_until = now + cfg.crash_cooldown_seconds

"""In-memory price history and guard trip state of one market. No I/O; time is passed in (seconds)."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field

from app.autotrade.config import AutoTradeConfig

SIDES = ("UP", "DOWN")
STEP = 0.5
EPS = 1e-9


@dataclass
class SideState:
    samples: deque = field(default_factory=deque)  # (t, ask, bid)
    crash_until: float = 0.0
    jump_until: float = 0.0
    last_veto: float | None = None

    def asks(self, now: float, seconds: float) -> list[tuple[float, float]]:
        """(t, ask) inside the window, plus the last earlier sample (the price in force when it began)."""
        out: list[tuple[float, float]] = []
        for t, ask, _ in reversed(self.samples):
            if t > now + EPS:
                continue
            out.append((t, ask))
            if t <= now - seconds + EPS:
                break
        return out[::-1]

    def grid(self, now: float, seconds: float) -> list[float]:
        """Asks on a fixed 0.5 s grid (forward filled), so the number of book events does not matter."""
        rows = self.asks(now, seconds)
        if not rows:
            return []
        out: list[float] = []
        i = 0
        for k in range(int(seconds / STEP), -1, -1):
            t = now - k * STEP
            if t < rows[0][0] - EPS:
                continue
            while i + 1 < len(rows) and rows[i + 1][0] <= t + EPS:
                i += 1
            out.append(rows[i][1])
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
        while len(state.samples) > 1 and state.samples[1][0] < now - keep:
            state.samples.popleft()
        high = max(a for _, a in state.asks(now, cfg.crash_lookback_seconds))
        if cfg.crash_guard_enabled and high - ask >= cfg.crash_drop - EPS:
            state.crash_until = now + cfg.crash_cooldown_seconds
        if cfg.jump_guard_enabled and jump_detected(state, now, cfg):
            state.jump_until = now + cfg.crash_cooldown_seconds

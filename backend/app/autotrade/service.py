"""Auto Trade run state: its own Start/Stop, one position slot, cycles and exits.

Orders go through an injected port, so this module has no exchange or database code. The port's
position() is the source of truth for the slot: it survives restarts and unknown live order outcomes.
"""

from __future__ import annotations

import asyncio
from collections import deque
from dataclasses import dataclass
from typing import Callable, Protocol

from app.autotrade.config import AutoTradeConfig
from app.autotrade.engine import Decision, Snapshot, decide, exit_reason
from app.autotrade.guards import BtcView
from app.autotrade.state import MarketState


@dataclass(frozen=True)
class Holding:
    side: str
    shares: float
    avg_cost: float = 0.0
    pending: bool = False  # an order is unresolved: neither buy nor sell again


@dataclass(frozen=True)
class Gates:
    """Shared safety flags, judged by the host bot."""

    kill_switch: bool = False
    buy_guard_off: bool = False
    daily_limit: bool = False
    stale: bool = False


class Port(Protocol):
    def position(self, market_id: str) -> Holding | None: ...
    def gates(self) -> Gates: ...
    async def buy(self, market_id: str, side: str, notional: float, max_price: float) -> None: ...
    async def sell(self, market_id: str, side: str, reason: str) -> None: ...


class AutoTradeService:
    def __init__(
        self, port: Port, config: Callable[[], AutoTradeConfig],
        recorder: Callable[[str, float, float, Decision], None] | None = None,
    ) -> None:
        self._port = port
        self._recorder = recorder  # calibration log, only while running
        self._config = config
        self.running = False  # always STOPPED after a restart
        self.state = MarketState()
        self.entries = 0
        self.cycles = 0
        self._held = False  # shares were seen: their disappearance completes a cycle
        # seconds left when the open position was bought: its sell target follows that phase, not the clock
        self.entry_seconds_left: float | None = None
        self._lock = asyncio.Lock()
        self.last: Decision | None = None
        self.decisions: deque = deque(maxlen=50)  # (time, reason, side, ask)

    def start(self) -> None:
        self.running = True

    def stop(self) -> None:
        """No new buys. step() keeps managing an open position."""
        self.running = False

    def observe(self, market_id: str, now: float, quotes: dict[str, tuple[float | None, float | None]]) -> None:
        """Call on EVERY book event, also while stopped or busy, so the guards see the whole market."""
        if market_id != self.state.market_id:
            self.state.reset(market_id)
            self.entries = self.cycles = 0
            self._held = False
            self.entry_seconds_left = None
            self.last = None
        cfg = self._config()
        for side, (ask, bid) in quotes.items():
            self.state.observe(side, now, ask, bid, cfg)

    async def step(
        self, market_id: str, now: float, seconds_left: float, bids: dict[str, float | None], btc: BtcView = BtcView()
    ) -> Decision | None:
        """Exit or entry, at most one order. Calls arriving while an order is in flight are dropped."""
        if self._lock.locked() or market_id != self.state.market_id:
            return None
        async with self._lock:
            cfg = self._config()
            held = self._port.position(market_id)
            if held and held.shares > 0:
                self._held = True
            elif held is None and self._held:
                self._held = False
                self.entry_seconds_left = None
                self.cycles += 1
            gates = self._port.gates()
            decision = decide(
                self.state,
                Snapshot(
                    now=now, seconds_left=seconds_left, bids=bids, btc=btc, running=self.running,
                    kill_switch=gates.kill_switch, buy_guard_off=gates.buy_guard_off,
                    daily_limit=gates.daily_limit, stale=gates.stale, slot_busy=held is not None,
                    completed_cycles=self.cycles, entries=self.entries,
                ),
                cfg,
            )
            self._record(now, decision)
            if self.running and self._recorder is not None:
                self._recorder(market_id, now, seconds_left, decision)
            if held is not None:
                if seconds_left > 0 and held.shares > 0 and not held.pending:
                    why = exit_reason(bids.get(held.side), held.avg_cost, cfg, self.sell_phase_seconds(seconds_left))
                    if why:
                        await self._port.sell(market_id, held.side, why)
            elif decision.buy:
                await self._port.buy(market_id, decision.side, cfg.trade_amount_usdc, cfg.max_ask_at(seconds_left))
                after = self._port.position(market_id)
                if after is not None:  # a rejected buy leaves nothing and is not an entry
                    self.entries += 1
                    self._held = after.shares > 0
                    self.entry_seconds_left = seconds_left
            return decision

    def sell_phase_seconds(self, seconds_left: float | None) -> float | None:
        """Clock value that picks the sell target: the entry's phase while we hold, else the current time.

        A position bought in the early phase keeps the early sell price after the phase ends. After a
        restart the entry time is unknown, so the current phase is used.
        """
        return self.entry_seconds_left if self.entry_seconds_left is not None else seconds_left

    def _record(self, now: float, decision: Decision) -> None:
        if self.last is None or (decision.reason, decision.side) != (self.last.reason, self.last.side):
            self.decisions.append((now, decision.reason, decision.side, decision.ask))
        self.last = decision

"""The Auto Trade decision: snapshot + state in, decision + reason out. No I/O."""

from __future__ import annotations

from dataclasses import dataclass, field

from app.autotrade.config import AutoTradeConfig
from app.autotrade.guards import BtcView, evaluate_layers
from app.autotrade.state import EPS, SIDES, MarketState


@dataclass(frozen=True)
class Snapshot:
    now: float  # seconds
    seconds_left: float
    bids: dict[str, float | None]
    btc: BtcView = BtcView()
    running: bool = True
    kill_switch: bool = False
    buy_guard_off: bool = False
    daily_limit: bool = False
    stale: bool = False
    slot_busy: bool = False
    completed_cycles: int = 0  # buy -> sell cycles already finished in this market
    entries: int = 0  # buys already made in this market


@dataclass(frozen=True)
class Decision:
    reason: str
    side: str | None = None
    ask: float | None = None
    min_ask: float = 0.0
    shares: float = 0.0
    metrics: dict = field(default_factory=dict)  # per side

    @property
    def buy(self) -> bool:
        return self.reason == "OK_BUY"


def min_ask_for(completed_cycles: int, cfg: AutoTradeConfig, seconds_left: float | None = None) -> float:
    return cfg.min_ask_at(completed_cycles, seconds_left)


def decide(state: MarketState, snap: Snapshot, cfg: AutoTradeConfig) -> Decision:
    """Call after state.observe(). The only mutation is each side's last_veto (the "wait until calm" rule)."""
    min_ask = min_ask_for(snap.completed_cycles, cfg, snap.seconds_left)
    max_ask = cfg.max_ask_at(snap.seconds_left)
    now = snap.now
    results: dict[str, tuple[str, float]] = {}
    metrics: dict[str, dict] = {}
    in_band: list[str] = []

    # layers run on every call, also outside the window or while busy, so vetoes are remembered
    for side in SIDES:
        me = state.sides[side]
        behaviour, condition, metrics[side] = evaluate_layers(
            state, side, now, snap.seconds_left, snap.bids.get(side), snap.btc, cfg
        )
        ask = metrics[side]["ask"]
        if ask is None:
            results[side] = ("NO_HISTORY", 0.0)
            metrics[side].update(vetoes=[], reason="NO_HISTORY")
            continue
        band = min_ask - EPS <= ask <= max_ask + EPS
        if band:
            in_band.append(side)
        history = now - me.samples[0][0]
        veto = behaviour + (condition if band else [])
        if veto:
            me.last_veto = now
        if not band:
            reason = "ASK_ABOVE_MAX" if ask > max_ask else "ASK_BELOW_MIN"
        elif history < cfg.min_history_seconds - EPS:
            reason = "NO_HISTORY"
        elif veto:
            reason = veto[0]
        elif me.last_veto is not None and not _calm(me, now, cfg):
            reason = "WAITING_CALM"
        else:
            me.last_veto = None
            reason = "OK_BUY"
        results[side] = (reason, ask)
        # per side, for the calibration log: every layer that objects now, also outside the buy band
        metrics[side].update(vetoes=list(dict.fromkeys(behaviour + condition)), reason=reason)

    def answer(reason: str, side: str | None = None) -> Decision:
        ask = results[side][1] if side else None
        shares = cfg.trade_amount_usdc / ask if reason == "OK_BUY" and ask else 0.0
        return Decision(reason, side, ask, min_ask, shares, metrics)

    for blocked, reason in (
        (not snap.running, "AUTOTRADE_STOPPED"),
        (snap.kill_switch, "KILL_SWITCH"),
        (snap.buy_guard_off, "BUY_GUARD_OFF"),
        (snap.daily_limit, "DAILY_LIMIT"),
        (snap.stale, "STALE_BOOK"),
        (not (0 < snap.seconds_left and cfg.min_seconds_left < snap.seconds_left <= cfg.window_seconds), "OUTSIDE_WINDOW"),
        (snap.slot_busy, "SLOT_BUSY"),
        (0 < cfg.max_entries_per_market <= snap.entries, "MAX_ENTRIES"),
    ):
        if blocked:
            return answer(reason)
    if len(in_band) == 2:
        return answer("BOTH_SIDES_QUALIFY")
    # report the candidate side, or else the side the market favours
    side = in_band[0] if in_band else max(SIDES, key=lambda s: results[s][1])
    return answer(results[side][0], side)


def _calm(me, now: float, cfg: AutoTradeConfig) -> bool:
    if now - me.last_veto < cfg.calm_seconds - EPS:
        return False
    asks = [a for _, a in me.asks(now, cfg.calm_seconds)]
    return max(asks) - min(asks) <= cfg.calm_range + EPS


def exit_reason(
    best_bid: float | None, avg_cost: float | None, cfg: AutoTradeConfig, seconds_left: float | None = None
) -> str | None:
    if best_bid is None:
        return None
    if best_bid >= cfg.sell_price_at(seconds_left) - EPS:
        return "TAKE_PROFIT"
    if cfg.stop_loss_pct > 0 and avg_cost and best_bid <= avg_cost * (1 - cfg.stop_loss_pct / 100) + EPS:
        return "STOP_LOSS"
    return None

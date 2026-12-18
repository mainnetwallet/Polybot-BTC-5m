"""Guard layers (spec E-G). Pure: each reads state/inputs and reports whether it vetoes a buy."""

from __future__ import annotations

import math
from dataclasses import dataclass

from app.autotrade.config import AutoTradeConfig
from app.autotrade.state import EPS, MarketState
from app.strategy.hint import sigma_per_sqrt_s

# short lag so a 20 s window has enough pairs; only used for the short / long RATIO
RATIO_LAG_S = 2.0
RATIO_MIN_PAIRS = 8
# the ticks of the lookback must cover at least this share of it (a stale or just-started feed has no trend)
TREND_MIN_COVERAGE = 0.5


@dataclass(frozen=True)
class BtcView:
    gap_usd: float | None = None  # Chainlink TWAP60 - price to beat (positive favours UP)
    sigma: float | None = None  # USD per sqrt(second), the direction hint's estimate
    sigma_ratio: float | None = None  # short window sigma / long window sigma
    # gap now - gap `gap_trend_lookback_seconds` ago, USD (positive = BTC moved up). The price to beat is fixed inside
    # a market, so this is the plain price change. None = fewer than two ticks in the lookback (no trend known).
    gap_trend: float | None = None


def btc_view(ticks: list[tuple[int, float]], now_ms: int, price: float | None, price_to_beat: float | None,
             cfg: AutoTradeConfig) -> BtcView:
    """Build the BTC inputs from (timestamp ms, price) ticks with the existing volatility model."""
    short = sigma_per_sqrt_s(ticks, now_ms, RATIO_LAG_S, cfg.vol_short_seconds, RATIO_MIN_PAIRS)
    long = sigma_per_sqrt_s(ticks, now_ms, RATIO_LAG_S, cfg.vol_long_seconds, RATIO_MIN_PAIRS)
    gap = None if price is None or price_to_beat is None else price - price_to_beat
    trend = gap_trend(ticks, now_ms, price, cfg.gap_trend_lookback_seconds) if gap is not None else None
    return BtcView(gap, sigma_per_sqrt_s(ticks, now_ms), short / long if short and long else None, trend)


def gap_trend(ticks: list[tuple[int, float]], now_ms: int, price: float | None, lookback_s: float) -> float | None:
    """Gap now minus the gap `lookback_s` ago, in USD, or None when there is no usable trend.

    The price to beat does not move inside a market, so gap_now - gap_then = price_now - price_then and the
    price to beat cancels out. The reference is the oldest tick inside the lookback; at least two ticks must be
    in it and they must span TREND_MIN_COVERAGE of it, otherwise the feed is too thin or stale to judge.
    """
    if price is None:
        return None
    start_ms = now_ms - lookback_s * 1000.0
    rows = sorted((t, p) for t, p in ticks if start_ms <= t <= now_ms and p > 0)
    if len(rows) < 2 or now_ms - rows[0][0] < lookback_s * 1000.0 * TREND_MIN_COVERAGE - EPS:
        return None
    return price - rows[0][1]


def chop_metrics(grid: list[float], min_move: float) -> tuple[float, float, int]:
    """(path, efficiency ratio, zig-zag reversals). A flat price has path 0 and counts as efficient."""
    if not grid:
        return 0.0, 1.0, 0
    path = sum(abs(b - a) for a, b in zip(grid, grid[1:]))
    er = abs(grid[-1] - grid[0]) / path if path > EPS else 1.0
    swings, direction, low, high = 0, 0, grid[0], grid[0]
    for value in grid[1:]:
        low, high = min(low, value), max(high, value)
        if direction >= 0 and high - value >= min_move - EPS:
            swings += direction == 1
            direction, low, high = -1, value, value
        elif direction <= 0 and value - low >= min_move - EPS:
            swings += direction == -1
            direction, low, high = 1, value, value
    return path, er, swings


def evaluate_layers(state: MarketState, side: str, now: float, seconds_left: float, bid: float | None,
                    btc: BtcView, cfg: AutoTradeConfig) -> tuple[list[str], list[str], dict]:
    """(behaviour vetoes, condition vetoes, metrics) for one side. Listed in priority order."""
    me = state.sides[side]
    other = state.sides["DOWN" if side == "UP" else "UP"]
    ask = me.samples[-1][1] if me.samples else None
    behaviour: list[str] = []
    condition: list[str] = []

    if cfg.crash_guard_enabled and now < me.crash_until:
        behaviour.append("CRASH_GUARD")

    flip_until = 0.0
    if cfg.flip_guard_enabled:
        hold = max(cfg.flip_lookback_seconds, cfg.flip_cooldown_seconds)
        last_hit = other.last_at_or_above(now, cfg.flip_lookback_seconds, cfg.flip_other_side_min - EPS)
        if last_hit is not None and now - last_hit <= hold + EPS:
            flip_until = last_hit + hold
            behaviour.append("FLIP_GUARD")

    path, er, swings = chop_metrics(me.grid(now, cfg.chop_window_seconds), cfg.chop_min_move)
    if cfg.chop_guard_enabled and (
        (path >= cfg.chop_min_path - EPS and er < cfg.chop_max_er) or swings >= cfg.chop_max_swings
    ):
        behaviour.append("CHOP_GUARD")

    if cfg.jump_guard_enabled and now < me.jump_until:
        behaviour.append("JUMP_GUARD")

    spread = None if bid is None or ask is None else round(ask - bid, 4)
    if cfg.max_spread > 0 and (spread is None or spread > cfg.max_spread + EPS):
        condition.append("SPREAD_TOO_WIDE")

    favourable = None if btc.gap_usd is None else (btc.gap_usd if side == "UP" else -btc.gap_usd)
    z = None
    if favourable is not None and btc.sigma:
        z = favourable / (btc.sigma * math.sqrt(max(seconds_left, 1.0)))
    if cfg.min_z > 0:
        if z is None:
            condition.append("NO_BTC_DATA")
        elif z < cfg.min_z:
            condition.append("Z_TOO_LOW")
    if cfg.vol_spike_ratio > 0:
        if btc.sigma_ratio is None:
            condition.append("NO_BTC_DATA")
        elif btc.sigma_ratio >= cfg.vol_spike_ratio:
            behaviour.append("VOL_SPIKE")
    if cfg.min_gap_usd > 0:
        if favourable is None:
            condition.append("NO_BTC_DATA")
        elif favourable < cfg.min_gap_usd:
            condition.append("GAP_TOO_SMALL")
    # gap trend guard: never buy UP while the gap is falling, never buy DOWN while it is rising
    if cfg.gap_trend_guard_enabled:
        if btc.gap_trend is None:
            condition.append("NO_BTC_DATA")
        else:
            against = -btc.gap_trend if side == "UP" else btc.gap_trend  # > 0 = moving against this side
            if against > cfg.gap_trend_min_move_usd + EPS:
                condition.append("GAP_TREND_AGAINST")

    metrics = {"ask": ask, "bid": bid, "spread": spread, "path": round(path, 4), "er": round(er, 4), "swings": swings,
               "z": None if z is None else round(z, 3),
               "gap_trend": None if btc.gap_trend is None else round(btc.gap_trend, 4), "sigma_ratio": btc.sigma_ratio,
               "crash_until": me.crash_until, "jump_until": me.jump_until, "flip_until": flip_until}
    return behaviour, condition, metrics

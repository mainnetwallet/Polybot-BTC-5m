"""Direction hint for the one-tap buy: which way is the round more likely to end?

This is a HINT, not a prediction engine. A 5-minute BTC round starts as a coin flip and nothing here
changes that. What it does measure is how the round stands right now:

    P(UP) ~= Phi( gap / (sigma * sqrt(seconds_left)) )

  gap          = current Chainlink TWAP60 price minus the price to beat (the same series Polymarket settles on)
  sigma        = recent volatility of that same series, in USD per sqrt(second)
  seconds_left = time until the round ends

A big gap with little time left is a strong lean. A small gap with a lot of time left stays near 50 %.
The hint also compares its probability with the ask of each side, so "edge" is the part the market may
not have priced in yet: edge = P(side wins) - ask of that side. Fees and slippage are NOT included, and
live trading showed they can eat a few cents, so treat a small edge as no edge.

Nothing in this module touches the network, the database or the order path: it only reads numbers.
"""

from __future__ import annotations

import math
from typing import Iterable

VOL_LAG_S = 30.0  # increments are measured over this lag, then scaled to one second
VOL_LOOKBACK_S = 600.0  # the last 10 minutes of ticks feed the volatility estimate
MIN_VOL_PAIRS = 20  # fewer lagged pairs than this = no volatility yet = no hint
MIN_SIGMA_REL = 2e-5  # floor, as a fraction of the price per sqrt(second): a flat tape must not give infinite certainty
P_CLAMP = 0.005  # a hint never says 0 % or 100 %

STRONG = 0.85
LEAN = 0.65


def _phi(z: float) -> float:
    """Standard normal CDF."""
    return 0.5 * (1.0 + math.erf(z / math.sqrt(2.0)))


def sigma_per_sqrt_s(
    ticks: Iterable[tuple[int, float]],
    now_ms: int,
    lag_s: float = VOL_LAG_S,
    lookback_s: float = VOL_LOOKBACK_S,
) -> float | None:
    """Volatility of the price series in USD per sqrt(second), or None while there is too little history.

    Uses increments over a ~30 s lag instead of tick to tick: the series is a 60 s TWAP, so consecutive
    ticks are strongly correlated and tick to tick moves would understate the real volatility.
    sigma^2 = mean( increment^2 / dt ), zero drift assumed (drift is tiny over a few minutes).
    """
    rows = sorted((t, p) for t, p in ticks if now_ms - lookback_s * 1000.0 <= t <= now_ms and p > 0)
    if len(rows) < 2:
        return None
    lag_ms = lag_s * 1000.0
    total = 0.0
    pairs = 0
    j = 0
    for i in range(len(rows)):
        t_i, p_i = rows[i]
        # latest earlier tick that is at least one lag old
        while j + 1 < i and rows[j + 1][0] <= t_i - lag_ms:
            j += 1
        t_j, p_j = rows[j]
        dt = (t_i - t_j) / 1000.0
        if j >= i or dt < lag_s * 0.8 or dt > lag_s * 2.0:
            continue
        total += ((p_i - p_j) ** 2) / dt
        pairs += 1
    if pairs < MIN_VOL_PAIRS:
        return None
    sigma = math.sqrt(total / pairs)
    floor = rows[-1][1] * MIN_SIGMA_REL
    return max(sigma, floor)


def direction_hint(
    price: float | None,
    price_to_beat: float | None,
    seconds_left: float | None,
    sigma: float | None,
    up_ask: float | None = None,
    down_ask: float | None = None,
) -> dict:
    """The hint payload. Never raises; every missing input gives {"available": False, "reason": ...}."""
    if price is None or price_to_beat is None:
        return {"available": False, "reason": "waiting for the BTC price and the price to beat"}
    if seconds_left is None or seconds_left <= 0:
        return {"available": False, "reason": "round is over"}
    if sigma is None or sigma <= 0:
        return {"available": False, "reason": "collecting BTC history"}

    gap = price - price_to_beat
    t = max(float(seconds_left), 1.0)
    z = gap / (sigma * math.sqrt(t))
    p_up = min(1.0 - P_CLAMP, max(P_CLAMP, _phi(z)))
    p_down = 1.0 - p_up
    lean = "UP" if p_up >= 0.5 else "DOWN"
    p_lean = max(p_up, p_down)
    strength = "strong" if p_lean >= STRONG else "lean" if p_lean >= LEAN else "toss-up"

    return {
        "available": True,
        "lean": lean,
        "strength": strength,
        "p_up": round(p_up, 4),
        "p_down": round(p_down, 4),
        "p_lean": round(p_lean, 4),
        "gap": round(gap, 2),
        "sigma": round(sigma, 4),
        "seconds_left": round(float(seconds_left), 1),
        "edge_up": round(p_up - up_ask, 4) if up_ask is not None else None,
        "edge_down": round(p_down - down_ask, 4) if down_ask is not None else None,
    }

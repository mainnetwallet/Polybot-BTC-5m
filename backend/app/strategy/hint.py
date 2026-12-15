"""Direction hint for the one-tap buy: which way is the round more likely to end?

This is a HINT, not a prediction engine. A 5-minute BTC round starts as a coin flip and nothing here
changes that. What it does measure is how the round stands right now:

    P(UP) ~= Phi( gap / (sigma * sqrt(seconds_left)) )

  gap          = current Chainlink TWAP60 price minus the price to beat (the same series Polymarket settles on)
  sigma        = recent volatility of that same series, in USD per sqrt(second)
  seconds_left = time until the round ends

A big gap with little time left is a strong lean. A small gap with a lot of time left stays near 50 %.
The hint also compares its probability with the ask of each side, so "edge" is the part the market may
not have priced in yet: edge = P(side wins) - ask of that side - taker fee per share. The fee is the
documented crypto fee (rate * (p * (1 - p)) ** exponent, the same formula the engines use). Slippage is NOT
included, and live trading showed it can eat a few cents, so treat a small edge as no edge.

The two asks add up to about 100 cents, so the likelier side is often the expensive one and the other side
is the one with the positive edge. The hint therefore also names the best side (the highest edge), which is
not always the side it leans to.

Nothing in this module touches the network, the database or the order path: it only reads numbers.
"""

from __future__ import annotations

import math
from typing import Iterable

VOL_LAG_S = 30.0  # increments are measured over this lag, then scaled to one second
TWAP_WINDOW_S = 60.0  # the price series is a 60 s TWAP (a moving average of the raw price)
VOL_LOOKBACK_S = 600.0  # the last 10 minutes of ticks feed the volatility estimate
MIN_VOL_PAIRS = 20  # fewer lagged pairs than this = no volatility yet = no hint
MIN_SIGMA_REL = 2e-5  # floor, as a fraction of the price per sqrt(second): a flat tape must not give infinite certainty
P_CLAMP = 0.03  # a hint never says more than 97 %: real BTC has fatter tails than the normal curve

STRONG = 0.85
LEAN = 0.65


def _phi(z: float) -> float:
    """Standard normal CDF."""
    return 0.5 * (1.0 + math.erf(z / math.sqrt(2.0)))


def twap_sigma_correction(lag_s: float = VOL_LAG_S, window_s: float = TWAP_WINDOW_S) -> float:
    """Factor that turns the volatility seen in a moving-average series into the raw price's volatility.

    A TWAP over `window_s` smooths the price, so its increments over a lag `h` carry only
    (h - h^2/w + h^3/(3 w^2)) / h of the raw variance per second (h = 30 s, w = 60 s: about 0.58, so the
    measured sigma is ~0.76 of the real one). Dividing by that corrects the estimate (about 1.31 here).
    """
    h, w = float(lag_s), float(window_s)
    if h <= 0 or w <= 0 or h > w:
        return 1.0
    return math.sqrt(h / (h - h * h / w + h**3 / (3.0 * w * w)))


def sigma_per_sqrt_s(
    ticks: Iterable[tuple[int, float]],
    now_ms: int,
    lag_s: float = VOL_LAG_S,
    lookback_s: float = VOL_LOOKBACK_S,
    min_pairs: int = MIN_VOL_PAIRS,
) -> float | None:
    """Volatility of the price series in USD per sqrt(second), or None while there is too little history.

    Uses increments over a ~30 s lag instead of tick to tick: the series is a 60 s TWAP, so consecutive
    ticks are strongly correlated and tick to tick moves would understate the real volatility.
    sigma^2 = mean( increment^2 / dt ), zero drift assumed (drift is tiny over a few minutes), then multiplied
    by twap_sigma_correction() because the lagged increments of a 60 s TWAP understate the raw volatility.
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
    if pairs < min_pairs:
        return None
    sigma = math.sqrt(total / pairs) * twap_sigma_correction(lag_s)
    floor = rows[-1][1] * MIN_SIGMA_REL
    return max(sigma, floor)


def taker_fee_per_share(ask: float | None, rate: float, exponent: float) -> float:
    """Taker fee in USDC per share bought at `ask` (docs.polymarket.com/trading/fees)."""
    if ask is None or ask <= 0 or ask >= 1 or rate <= 0:
        return 0.0
    return rate * ((ask * (1.0 - ask)) ** exponent)


def direction_hint(
    price: float | None,
    price_to_beat: float | None,
    seconds_left: float | None,
    sigma: float | None,
    up_ask: float | None = None,
    down_ask: float | None = None,
    fee_rate: float = 0.0,
    fee_exponent: float = 1.0,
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

    edge_up = p_up - up_ask - taker_fee_per_share(up_ask, fee_rate, fee_exponent) if up_ask is not None else None
    edge_down = (
        p_down - down_ask - taker_fee_per_share(down_ask, fee_rate, fee_exponent) if down_ask is not None else None
    )
    edges = {side: e for side, e in (("UP", edge_up), ("DOWN", edge_down)) if e is not None}
    best_side = max(edges, key=lambda side: edges[side]) if edges else None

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
        # P(side wins) - ask - taker fee; slippage is not included
        "edge_up": round(edge_up, 4) if edge_up is not None else None,
        "edge_down": round(edge_down, 4) if edge_down is not None else None,
        # the side with the highest edge (not always the side the round leans to) and that edge
        "best_side": best_side,
        "best_edge": round(edges[best_side], 4) if best_side else None,
    }

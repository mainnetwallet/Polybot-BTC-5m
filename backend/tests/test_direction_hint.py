from __future__ import annotations

import math
import random

from app.strategy.hint import direction_hint, sigma_per_sqrt_s


def _walk(n: int, step: float, start: float = 70_000.0, seed: int = 7) -> list[tuple[int, float]]:
    rng = random.Random(seed)
    price = start
    rows = []
    for i in range(n):
        price += rng.gauss(0, step)
        rows.append((1_000_000 + i * 1000, price))
    return rows


def test_sigma_needs_history():
    assert sigma_per_sqrt_s([], 1_000_000) is None
    assert sigma_per_sqrt_s(_walk(10, 1.0), 1_000_000 + 10_000) is None


def test_sigma_matches_a_known_random_walk():
    rows = _walk(600, 2.0)
    sigma = sigma_per_sqrt_s(rows, rows[-1][0])
    assert sigma is not None
    assert 1.5 < sigma < 2.6  # true value is 2.0 USD per sqrt(second)


def test_sigma_has_a_floor_on_a_flat_tape():
    rows = [(1_000_000 + i * 1000, 70_000.0) for i in range(300)]
    sigma = sigma_per_sqrt_s(rows, rows[-1][0])
    assert sigma is not None and sigma >= 70_000.0 * 2e-5 - 1e-9


def test_hint_unavailable_without_inputs():
    assert direction_hint(None, 70_000, 60, 2.0)["available"] is False
    assert direction_hint(70_000, None, 60, 2.0)["available"] is False
    assert direction_hint(70_000, 70_000, 0, 2.0)["available"] is False
    assert direction_hint(70_000, 70_000, 60, None)["available"] is False


def test_level_price_is_a_toss_up():
    hint = direction_hint(70_000, 70_000, 120, 2.0, up_ask=0.5, down_ask=0.5)
    assert hint["available"] and hint["strength"] == "toss-up"
    assert math.isclose(hint["p_up"], 0.5, abs_tol=1e-3)


def test_same_gap_is_stronger_with_less_time_left():
    far = direction_hint(70_020, 70_000, 240, 2.0)
    near = direction_hint(70_020, 70_000, 20, 2.0)
    assert far["lean"] == near["lean"] == "UP"
    assert near["p_lean"] > far["p_lean"]


def test_down_side_and_edge():
    hint = direction_hint(69_950, 70_000, 15, 2.0, up_ask=0.10, down_ask=0.80)
    assert hint["lean"] == "DOWN" and hint["strength"] == "strong"
    assert hint["edge_down"] > 0.1  # the market has not priced it all in
    assert hint["edge_up"] < 0


def test_probability_is_never_certain():
    hint = direction_hint(71_000, 70_000, 1, 0.5)
    assert hint["p_up"] <= 0.995 and hint["p_down"] >= 0.005


def test_feed_volatility_and_bot_hint_never_raise():
    from datetime import datetime, timedelta, timezone

    from app.config.settings import Settings
    from app.market_data.btc_price import BtcPriceFeed

    feed = BtcPriceFeed(Settings())
    assert feed.volatility() is None  # no ticks yet: no volatility, so no hint
    now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    for i, (_, price) in enumerate(_walk(400, 2.0)):
        feed._record(now_ms - (400 - i) * 1000, price)
    feed._sigma_cache = (0, None)
    assert feed.volatility() is not None

from __future__ import annotations

import math
import random

from app.strategy.hint import direction_hint, sigma_per_sqrt_s, taker_fee_per_share, twap_sigma_correction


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


def _twap60(rows: list[tuple[int, float]]) -> list[tuple[int, float]]:
    """The 60 s moving average of a 1 s price series: what the BTC feed really delivers."""
    out = []
    for i in range(59, len(rows)):
        out.append((rows[i][0], sum(p for _, p in rows[i - 59 : i + 1]) / 60.0))
    return out


def test_sigma_recovers_the_raw_volatility_from_a_twap60_series():
    raw = _walk(2400, 2.0)  # true value is 2.0 USD per sqrt(second) on the raw price
    series = _twap60(raw)
    sigma = sigma_per_sqrt_s(series, series[-1][0])
    assert sigma is not None
    assert 1.7 < sigma < 2.35  # without the TWAP correction this reads ~1.5


def test_twap_correction_is_about_1_31_for_a_30s_lag_on_a_60s_twap():
    assert math.isclose(twap_sigma_correction(30.0, 60.0), 1.309, abs_tol=0.005)
    assert twap_sigma_correction(0.0, 60.0) == 1.0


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
    assert hint["p_up"] <= 0.97 and hint["p_down"] >= 0.03


def test_edge_is_after_the_taker_fee():
    free = direction_hint(70_010, 70_000, 60, 2.0, up_ask=0.60, down_ask=0.42)
    paid = direction_hint(70_010, 70_000, 60, 2.0, up_ask=0.60, down_ask=0.42, fee_rate=0.07)
    fee = taker_fee_per_share(0.60, 0.07, 1.0)
    assert math.isclose(fee, 0.07 * 0.6 * 0.4, abs_tol=1e-12)
    assert math.isclose(free["edge_up"] - paid["edge_up"], fee, abs_tol=1e-3)
    assert taker_fee_per_share(None, 0.07, 1.0) == 0.0 and taker_fee_per_share(1.0, 0.07, 1.0) == 0.0


def test_best_side_can_be_the_side_the_round_does_not_lean_to():
    # the round leans UP (about 55 %) but UP costs 70 cents: the cheap DOWN is the value
    hint = direction_hint(70_002, 70_000, 120, 2.0, up_ask=0.70, down_ask=0.32, fee_rate=0.07)
    assert hint["lean"] == "UP" and hint["strength"] == "toss-up"
    assert hint["edge_up"] < 0 < hint["edge_down"]
    assert hint["best_side"] == "DOWN" and hint["best_edge"] == hint["edge_down"]


def test_best_side_is_none_without_asks():
    hint = direction_hint(70_010, 70_000, 60, 2.0)
    assert hint["best_side"] is None and hint["best_edge"] is None


def test_checkpoint_log_writes_each_checkpoint_once_and_never_a_stale_one(tmp_path):
    from types import SimpleNamespace

    from app.services.bot import HINT_LOG_HEADER, TradingBot

    log = tmp_path / "hint.csv"
    bot = SimpleNamespace(settings=SimpleNamespace(hint_log_file=str(log)), _hint_logged={})
    market = SimpleNamespace(market_id="m1")

    def hint(left):
        return direction_hint(70_020, 70_000, left, 2.0, up_ask=0.8, down_ask=0.22, fee_rate=0.07)

    for left in (300, 200, 119.5, 119.0, 60.0, 59.9, 30.0, 14.9):
        TradingBot._log_hint_checkpoint(bot, market, hint(left), 0.8, 0.22)
    rows = log.read_text().splitlines()
    assert rows[0] + "\n" == HINT_LOG_HEADER
    assert [row.split(",")[1] for row in rows[1:]] == ["120", "60", "30", "15"]

    # a bot started late in the round (20 s left) must not log the 120/60/30 s lines
    late_log = tmp_path / "late.csv"
    late = SimpleNamespace(settings=SimpleNamespace(hint_log_file=str(late_log)), _hint_logged={})
    TradingBot._log_hint_checkpoint(late, market, hint(20.0), 0.8, 0.22)
    assert not late_log.exists()

    # an empty HINT_LOG_FILE switches the log off
    off = SimpleNamespace(settings=SimpleNamespace(hint_log_file=""), _hint_logged={})
    TradingBot._log_hint_checkpoint(off, market, hint(60.0), 0.8, 0.22)
    assert off._hint_logged == {}

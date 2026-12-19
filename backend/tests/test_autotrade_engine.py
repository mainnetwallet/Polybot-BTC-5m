import pytest

from app.autotrade.config import AutoTradeConfig
from app.autotrade.engine import Snapshot, decide, exit_reason
from app.autotrade.guards import BtcView, btc_view, chop_metrics
from app.autotrade.state import MarketState

GOOD = BtcView(gap_usd=80, sigma=2, sigma_ratio=1.0, gap_trend=0.0)


def run(asks, cfg=None, spread=0.01, down=None, **kw):
    """Feed one UP ask per 0.5 s (DOWN mirrors it unless given) and return the last decision."""
    cfg = cfg or AutoTradeConfig()
    state, decision = MarketState(), None
    state.reset("m")
    fields = {"seconds_left": 60, "btc": GOOD, **kw}
    for i, up in enumerate(asks):
        now = i * 0.5
        other = down[i] if down else round(1.01 - up, 4)
        bids = {"UP": round(up - spread, 4), "DOWN": round(other - spread, 4)}
        state.observe("UP", now, up, bids["UP"], cfg)
        state.observe("DOWN", now, other, bids["DOWN"], cfg)
        decision = decide(state, Snapshot(now=now, bids=bids, **fields), cfg)
    return decision


def flat(ask, seconds=8):
    return [ask] * int(seconds * 2 + 1)


@pytest.mark.parametrize("ask,left,reason", [
    (0.91, 120, "OUTSIDE_WINDOW"), (0.92, 0, "OUTSIDE_WINDOW"),
    # late phase (50 s and below): first entry 0.90 .. 0.94
    (0.90, 40, "OK_BUY"), (0.899, 40, "ASK_BELOW_MIN"), (0.94, 40, "OK_BUY"),
    (0.941, 40, "ASK_ABOVE_MAX"), (0.95, 40, "ASK_ABOVE_MAX"), (0.90, 50, "OK_BUY"), (0.87, 50, "ASK_BELOW_MIN"),
])
def test_window_and_band(ask, left, reason):
    assert run(flat(ask), seconds_left=left).reason == reason


@pytest.mark.parametrize("ask,left,reason", [
    # early phase (above 50 s up to 100 s): 0.87 .. 0.93, for the first entry and every re-entry
    (0.87, 100, "OK_BUY"), (0.869, 100, "ASK_BELOW_MIN"), (0.93, 100, "OK_BUY"), (0.931, 100, "ASK_ABOVE_MAX"),
    (0.94, 60, "ASK_ABOVE_MAX"), (0.87, 50.5, "OK_BUY"), (0.90, 75, "OK_BUY"),
])
@pytest.mark.parametrize("cycles", [0, 1])
def test_early_band(ask, left, reason, cycles):
    assert run(flat(ask), seconds_left=left, completed_cycles=cycles).reason == reason


def test_early_phase_can_be_switched_off():
    cfg = AutoTradeConfig(early_seconds=0)
    assert run(flat(0.88), cfg, seconds_left=80).reason == "ASK_BELOW_MIN"
    assert run(flat(0.94), cfg, seconds_left=80).reason == "OK_BUY"


@pytest.mark.parametrize("cycles", [1, 2, 7])
def test_reentry_min(cycles):  # late phase: first entry 0.90, re-entry 0.87
    assert run(flat(0.87), seconds_left=40, completed_cycles=cycles).reason == "OK_BUY"
    assert run(flat(0.869), seconds_left=40, completed_cycles=cycles).reason == "ASK_BELOW_MIN"


@pytest.mark.parametrize("flag,reason", [
    ({"running": False}, "AUTOTRADE_STOPPED"), ({"kill_switch": True}, "KILL_SWITCH"),
    ({"buy_guard_off": True}, "BUY_GUARD_OFF"), ({"daily_limit": True}, "DAILY_LIMIT"),
    ({"stale": True}, "STALE_BOOK"), ({"slot_busy": True}, "SLOT_BUSY"),
])
def test_gates(flag, reason):
    assert run(flat(0.92), **flag).reason == reason


def test_history_and_both_sides():
    assert run(flat(0.92, 1.5)).reason == "NO_HISTORY"
    assert run(flat(0.92, 2)).reason == "OK_BUY"
    assert run(flat(0.92), down=flat(0.91), spread=0.01).reason == "BOTH_SIDES_QUALIFY"


@pytest.mark.parametrize("low", [0.85, 0.80])
def test_crash(low):
    fall = flat(0.95) + [low] * 2
    assert run(fall + [0.90] * 4).reason == "CRASH_GUARD"
    assert run(fall + [0.90] * 50).reason == "OK_BUY"


def test_crash_needs_a_10_cent_fall_within_5_seconds():
    only_crash = AutoTradeConfig(jump_guard_enabled=False, chop_guard_enabled=False, calm_seconds=0)
    assert run(flat(0.95) + [0.86] + [0.90] * 4, only_crash).reason == "OK_BUY"  # 9 cents
    assert run(flat(0.95) + [0.85] + [0.90] * 4, only_crash).reason == "CRASH_GUARD"


def test_slow_drift_is_allowed():
    drift = [round(0.95 - 0.05 * i / 120, 4) for i in range(121)]
    assert run(drift).reason == "OK_BUY"


def test_flip():
    down_first = [0.85] * 12
    up_first = [0.20] * 12
    assert run(up_first + flat(0.92, 15), down=down_first + flat(0.09, 15)).reason == "FLIP_GUARD"
    assert run(up_first + flat(0.92, 40), down=down_first + flat(0.09, 40)).reason == "OK_BUY"


def test_chop():
    zigzag = ([0.90] * 2 + [0.93] * 2) * 5 + [0.91]
    assert run(zigzag).reason == "CHOP_GUARD"
    assert run(zigzag + flat(0.91, 12)).reason == "OK_BUY"
    assert run(zigzag, AutoTradeConfig(chop_guard_enabled=False, jump_guard_enabled=False, calm_seconds=0)).buy
    assert chop_metrics([0.90, 0.91, 0.92, 0.93], 0.02)[1] == pytest.approx(1)
    path, er, _ = chop_metrics([0.90, 0.95, 0.90], 0.02)
    assert (round(path, 2), er) == (0.10, 0)
    assert chop_metrics([0.9] * 5, 0.02) == (0, 1.0, 0)


def test_spread():
    assert run(flat(0.92), spread=0.06).reason == "SPREAD_TOO_WIDE"
    assert run(flat(0.92), spread=0.05).reason == "OK_BUY"
    assert run(flat(0.92), AutoTradeConfig(max_spread=0), spread=0.2).buy


@pytest.mark.parametrize("btc,reason", [
    (BtcView(20, 10, 1.0, 0.0), "Z_TOO_LOW"), (BtcView(80, 2, 1.0, 0.0), "OK_BUY"),
    (BtcView(80, 2, 2.5, 0.0), "VOL_SPIKE"), (BtcView(), "NO_BTC_DATA"),
])
def test_btc_layers(btc, reason):
    assert run(flat(0.92), btc=btc).reason == reason
    off = AutoTradeConfig(min_z=0, vol_spike_ratio=0, min_gap_usd=0, gap_trend_guard_enabled=False)
    assert run(flat(0.92), off, btc=btc).buy


def test_min_z_defaults_to_0_4():
    # 0.8 blocked almost every late-window buy: the 60 s TWAP barely moves near the end, but z assumes a raw random walk
    assert AutoTradeConfig().min_z == 0.4


def test_min_gap_defaults_to_30_dollars():
    assert AutoTradeConfig().min_gap_usd == 30


def test_gap_below_30_blocks_the_buy_and_30_allows_it():
    # min_z off so that only the gap rule can object (z is also low whenever the gap is)
    gap_only = AutoTradeConfig(min_z=0, gap_trend_guard_enabled=False)

    def up(gap):
        return run(flat(0.92), gap_only, btc=BtcView(gap_usd=gap, sigma=0.01, sigma_ratio=1.0, gap_trend=0.0))

    assert up(29.99).reason == "GAP_TOO_SMALL"
    assert up(0).reason == "GAP_TOO_SMALL"
    assert up(-50).reason == "GAP_TOO_SMALL"  # BTC on the wrong side of the price to beat
    assert up(30).reason == "OK_BUY"
    assert up(31).reason == "OK_BUY"


def test_gap_rule_is_side_aware_for_down():
    # DOWN is the favourite (0.92), UP the long shot (0.09): the gap must be 30 BELOW the price to beat
    gap_only = AutoTradeConfig(min_z=0, gap_trend_guard_enabled=False)

    def down(gap):
        return run(flat(0.09), gap_only, down=flat(0.92), btc=BtcView(gap_usd=gap, sigma=0.01, sigma_ratio=1.0, gap_trend=0.0))

    assert down(-29.99).reason == "GAP_TOO_SMALL"
    assert down(80).reason == "GAP_TOO_SMALL"  # BTC above the price to beat favours UP, not DOWN
    assert down(-30).reason == "OK_BUY"


def test_guard_metrics_carry_the_gap_in_each_sides_favour():
    # the guard panel shows this value next to the GAP_TOO_SMALL veto: positive = BTC on this side's side
    btc = BtcView(gap_usd=42.5, sigma=0.01, sigma_ratio=1.0, gap_trend=0.0)
    decision = run(flat(0.92), AutoTradeConfig(min_z=0), btc=btc)
    assert decision.metrics["UP"]["gap"] == 42.5
    assert decision.metrics["DOWN"]["gap"] == -42.5
    none = run(flat(0.92), AutoTradeConfig(min_z=0, min_gap_usd=0, gap_trend_guard_enabled=False), btc=BtcView())
    assert none.metrics["UP"]["gap"] is None


def test_missing_btc_gap_blocks_and_gap_zero_switches_the_rule_off():
    only_gap = AutoTradeConfig(min_z=0, vol_spike_ratio=0, gap_trend_guard_enabled=False)
    assert run(flat(0.92), only_gap, btc=BtcView(sigma_ratio=1.0)).reason == "NO_BTC_DATA"
    off = AutoTradeConfig(min_z=0, vol_spike_ratio=0, min_gap_usd=0, gap_trend_guard_enabled=False)
    assert run(flat(0.92), off, btc=BtcView(gap_usd=1, sigma_ratio=1.0)).buy


# ---- gap trend guard: the gap moves by `trend` USD per lookback (5 s); it blocks when the gap, kept moving against
# the side at that rate for min(seconds_left, 30 s), would end below min_gap_usd (0 = would cross the price to beat)
TREND_CFG = AutoTradeConfig(min_z=0, vol_spike_ratio=0, min_gap_usd=0)  # only the trend guard can object


def _trend_btc(trend, gap=80.0):
    return BtcView(gap_usd=gap, sigma=2, sigma_ratio=1.0, gap_trend=trend)


def test_gap_trend_defaults():
    cfg = AutoTradeConfig()
    assert (cfg.gap_trend_guard_enabled, cfg.gap_trend_lookback_seconds, cfg.gap_trend_min_move_usd) == (True, 5, 2)


def test_up_is_blocked_when_the_projected_gap_crosses_and_bought_when_it_trends_up():
    down = run(flat(0.92), TREND_CFG, btc=_trend_btc(-20.0))  # 4 USD/s x 30 s = 120 > 80
    assert down.reason == "GAP_TREND_AGAINST" and not down.buy
    assert down.metrics["UP"]["gap_trend"] == -20.0 and "GAP_TREND_AGAINST" in down.metrics["UP"]["vetoes"]
    assert run(flat(0.92), TREND_CFG, btc=_trend_btc(20.0)).buy


def test_down_is_blocked_when_the_projected_gap_crosses_and_bought_when_it_trends_down():
    def down_side(trend):  # DOWN is the favourite (0.92), UP the long shot (0.09); gap below the price to beat
        return run(flat(0.09), TREND_CFG, down=flat(0.92), btc=_trend_btc(trend, gap=-80.0))

    blocked = down_side(20.0)
    assert blocked.side == "DOWN" and blocked.reason == "GAP_TREND_AGAINST"
    assert down_side(-20.0).buy


def test_a_big_cushion_ignores_a_small_adverse_trend():
    assert run(flat(0.92), TREND_CFG, btc=_trend_btc(-2.0)).buy  # 80 - 0.4 x 30 = 68
    assert run(flat(0.09), TREND_CFG, down=flat(0.92), btc=_trend_btc(2.0, gap=-80.0)).buy


def test_a_thin_cushion_blocks_on_a_slight_adverse_trend():
    cfg = AutoTradeConfig(min_z=0, vol_spike_ratio=0, gap_trend_min_move_usd=0)  # min_gap_usd 30
    assert run(flat(0.92), cfg, btc=_trend_btc(-1.0, gap=35.0)).reason == "GAP_TREND_AGAINST"  # 35 - 0.2 x 30 = 29
    assert run(flat(0.92), cfg, btc=_trend_btc(-0.5, gap=35.0)).buy  # 32
    assert run(flat(0.92), cfg, btc=_trend_btc(1.0, gap=35.0)).buy
    assert run(flat(0.09), cfg, down=flat(0.92), btc=_trend_btc(1.0, gap=-35.0)).reason == "GAP_TREND_AGAINST"
    assert run(flat(0.09), cfg, down=flat(0.92), btc=_trend_btc(-1.0, gap=-35.0)).buy


def test_flat_trend_never_blocks():
    assert run(flat(0.92), TREND_CFG, btc=_trend_btc(0.0, gap=1.0)).buy


def test_projection_shrinks_with_the_time_left_and_is_capped_at_30_s():
    # gap 5, falling 1 USD/s: 3 s left -> 2 (still above 0), 10 s left -> -5 (crosses)
    assert run(flat(0.92), TREND_CFG, seconds_left=3, btc=_trend_btc(-5.0, gap=5.0)).buy
    assert run(flat(0.92), TREND_CFG, seconds_left=10, btc=_trend_btc(-5.0, gap=5.0)).reason == "GAP_TREND_AGAINST"
    # gap 50, falling 1 USD/s: capped at 30 s -> 20 (buy) even with 100 s left; uncapped it would be -50
    assert run(flat(0.92), TREND_CFG, seconds_left=100, btc=_trend_btc(-5.0, gap=50.0)).buy
    assert run(flat(0.92), TREND_CFG, seconds_left=30, btc=_trend_btc(-5.0, gap=50.0)).buy
    assert run(flat(0.92), TREND_CFG, seconds_left=100, btc=_trend_btc(-10.0, gap=50.0)).reason == "GAP_TREND_AGAINST"  # 50 - 2 x 30 = -10


def test_min_move_ignores_noise():
    cfg = AutoTradeConfig(min_z=0, vol_spike_ratio=0, min_gap_usd=0, gap_trend_min_move_usd=15)
    assert run(flat(0.92), cfg, btc=_trend_btc(-15.0)).buy  # exactly at the minimum: not beyond it
    assert run(flat(0.92), cfg, btc=_trend_btc(-16.0)).reason == "GAP_TREND_AGAINST"  # 80 - 3.2 x 30 = -16
    assert run(flat(0.09), cfg, down=flat(0.92), btc=_trend_btc(15.0, gap=-80.0)).buy
    assert run(flat(0.09), cfg, down=flat(0.92), btc=_trend_btc(16.0, gap=-80.0)).reason == "GAP_TREND_AGAINST"
    thin = AutoTradeConfig(min_z=0, vol_spike_ratio=0, gap_trend_min_move_usd=2)  # min_gap_usd 30
    assert run(flat(0.92), thin, btc=_trend_btc(-1.5, gap=31.0)).buy  # would project below 30, but it is under the noise floor


def test_no_trend_data_blocks_with_no_btc_data():
    assert run(flat(0.92), TREND_CFG, btc=_trend_btc(None)).reason == "NO_BTC_DATA"
    assert run(flat(0.92), TREND_CFG, btc=BtcView(gap_usd=None, sigma=2, sigma_ratio=1.0, gap_trend=1.0)).reason == "NO_BTC_DATA"


def test_guard_off_never_blocks_on_trend():
    off = AutoTradeConfig(min_z=0, vol_spike_ratio=0, min_gap_usd=0, gap_trend_guard_enabled=False)
    assert run(flat(0.92), off, btc=_trend_btc(-50.0)).buy
    assert run(flat(0.92), off, btc=_trend_btc(None)).buy
    assert run(flat(0.09), off, down=flat(0.92), btc=_trend_btc(50.0, gap=-80.0)).buy


def test_trend_veto_is_a_condition_veto_with_calm_wait():
    # outside the ask band it does not start the calm wait; in the band it does, and the wait ends when it is calm
    out_of_band = run(flat(0.80), TREND_CFG, btc=_trend_btc(-30.0))
    assert out_of_band.reason == "ASK_BELOW_MIN"
    cfg = AutoTradeConfig(min_z=0, vol_spike_ratio=0, min_gap_usd=0, calm_seconds=3)
    state = MarketState()
    state.reset("m")
    seen = []
    for i in range(30):
        now = i * 0.5
        trend = -30.0 if i < 8 else 3.0  # falls fast for 4 s, then rises
        bids = {"UP": 0.91, "DOWN": 0.08}
        state.observe("UP", now, 0.92, bids["UP"], cfg)
        state.observe("DOWN", now, 0.09, bids["DOWN"], cfg)
        seen.append(decide(state, Snapshot(now=now, seconds_left=60, bids=bids, btc=_trend_btc(trend)), cfg).reason)
    assert seen[7] == "GAP_TREND_AGAINST" and seen[8] == "WAITING_CALM" and seen[-1] == "OK_BUY"


def test_gap_trend_from_ticks():
    cfg = AutoTradeConfig()  # lookback 5 s
    ticks = [(i * 1000, 60000.0 + i) for i in range(20)]  # +1 USD per second
    now_ms = 19_000
    view = btc_view(ticks, now_ms, 60019.0, 60000.0, cfg)
    assert view.gap_usd == 19 and view.gap_trend == pytest.approx(5.0)  # oldest tick inside 5 s is t=14 s
    falling = [(i * 1000, 60100.0 - 2 * i) for i in range(20)]
    assert btc_view(falling, now_ms, 60062.0, 60000.0, cfg).gap_trend == pytest.approx(-10.0)
    assert btc_view(ticks, now_ms, 60019.0, 60000.0, AutoTradeConfig(gap_trend_lookback_seconds=10)).gap_trend == pytest.approx(10.0)


def test_gap_trend_is_a_fitted_slope_not_the_endpoints():
    cfg = AutoTradeConfig()  # lookback 5 s; ticks at 14..19 s rise 1 USD/s, but the oldest tick is a 3 USD high outlier
    ticks = [(14_000, 60017.0)] + [(i * 1000, 60000.0 + i) for i in range(15, 20)]
    # "newest minus oldest" would say +2; the fit uses every tick of the lookback, so one odd tick weighs less
    assert btc_view(ticks, 19_000, 60019.0, 60000.0, cfg).gap_trend == pytest.approx(2.857, abs=0.01)


def test_gap_trend_is_none_without_enough_ticks():
    cfg = AutoTradeConfig()
    assert btc_view([], 19_000, 60019.0, 60000.0, cfg).gap_trend is None
    assert btc_view([(18_000, 60018.0)], 19_000, 60019.0, 60000.0, cfg).gap_trend is None  # one tick
    assert btc_view([(18_000, 60018.0), (19_000, 60019.0)], 19_000, 60019.0, 60000.0, cfg).gap_trend is None  # 1 s of 5 s
    stale = [(i * 1000, 60000.0 + i) for i in range(10)]  # the feed stopped 10 s ago
    assert btc_view(stale, 19_000, 60019.0, 60000.0, cfg).gap_trend is None
    assert btc_view(stale, 9_000, None, 60000.0, cfg).gap_trend is None  # no price
    # the feed froze 2.6 s ago (> 50% of the 5 s lookback): old slope must not be projected; 2.4 s ago still counts
    frozen = [(i * 500, 60000.0 - i * 0.5) for i in range(35)]  # 0.5 s ticks, newest at 17 s
    assert btc_view(frozen, 19_600, 59983.0, 60000.0, cfg).gap_trend is None
    assert btc_view(frozen, 19_400, 59983.0, 60000.0, cfg).gap_trend is not None


def test_jump():
    cfg = AutoTradeConfig(crash_guard_enabled=False)
    assert run(flat(0.95, 20) + [0.90] * 4, cfg).reason == "JUMP_GUARD"
    assert run(flat(0.95, 20) + [0.91] * 4, cfg).reason == "OK_BUY"  # 4 cents is under the minimum
    jumpy = [0.93, 0.92] * 20 + [0.90]
    assert run(jumpy, AutoTradeConfig(chop_guard_enabled=False)).reason == "OK_BUY"


def test_btc_view_has_ratio_on_one_second_ticks():
    ticks = [(i * 1000, 60000 + (i % 2) * 5) for i in range(700)]
    view = btc_view(ticks, 699_000, 60100, 60000, AutoTradeConfig())
    assert view.gap_usd == 100 and view.sigma and view.sigma_ratio


def test_exit():
    cfg = AutoTradeConfig(stop_loss_pct=0)  # switched off
    assert exit_reason(0.98, 0.91, cfg) == "TAKE_PROFIT"
    assert exit_reason(0.96, 0.90, cfg, 60) == "TAKE_PROFIT" and exit_reason(0.959, 0.90, cfg, 60) is None  # early: 0.96
    assert exit_reason(0.96, 0.90, cfg, 50) is None and exit_reason(0.98, 0.90, cfg, 50) == "TAKE_PROFIT"  # late: 0.98
    assert exit_reason(0.979, 0.91, cfg) is None
    assert exit_reason(0.40, 0.91, cfg) is None


def test_default_stop_loss_is_15_percent_below_the_buy_price():
    cfg = AutoTradeConfig()
    assert exit_reason(0.79, 0.92, cfg) is None
    assert exit_reason(0.782, 0.92, cfg) == "STOP_LOSS"
    assert exit_reason(0.50, 0.92, cfg) == "STOP_LOSS"


def test_guard_metrics_tell_how_much_gap_min_z_needs():
    # z = gap / (sigma * sqrt(seconds_left)) >= min_z  <=>  gap >= min_z * sigma * sqrt(seconds_left)
    btc = BtcView(gap_usd=6, sigma=2.0, sigma_ratio=1.0, gap_trend=0.0)  # z = 6 / (2 * 5) = 0.6
    decision = run(flat(0.92), AutoTradeConfig(min_z=0.8, min_gap_usd=0, gap_trend_guard_enabled=False), btc=btc, seconds_left=25)
    assert decision.reason == "Z_TOO_LOW"
    assert decision.metrics["UP"]["z_gap_needed"] == pytest.approx(0.8 * 2.0 * 5.0)  # 8 USD
    off = run(flat(0.92), AutoTradeConfig(min_z=0, min_gap_usd=0, gap_trend_guard_enabled=False), btc=btc)
    assert off.metrics["UP"]["z_gap_needed"] is None


def test_size_and_daily_limit_defaults():
    cfg = AutoTradeConfig()
    assert (cfg.trade_amount_usdc, cfg.max_daily_loss, cfg.daily_profit_target) == (1.0, 2.0, 5.0)

from __future__ import annotations

from dataclasses import dataclass

from app.config.runtime import RuntimeSettings
from app.strategy.types import Signal


@dataclass(frozen=True)
class RiskDecision:
    approved: bool
    reason: str
    detail: str = ""


@dataclass
class RiskContext:
    now_ms: int
    kill_switch: bool
    account_balance: float
    daily_pnl: float
    trades_today: int
    open_positions: int
    market_active: bool
    market_expired: bool
    remaining_seconds: float
    # sides already held / working in this market; lets stage 2/3 add to a position
    exposed_sides: frozenset[str] = frozenset()
    # Current BTC price and the window's price to beat (same Chainlink TWAP60 series), for the
    # price-gap rule. None = unavailable; price_gap_issue says why.
    btc_price: float | None = None
    price_to_beat: float | None = None
    price_gap_issue: str = ""
    # Did stage 1 already buy in this market? (stage 1 stops buying once stage 2 starts if it did not.)
    stage1_bought: bool = False
    # Sides whose open position in this market is nothing but a Stage 0 holding. Stage 0 manages and
    # sells its own shares, so they do not count against max_open_positions for stages 1-3.
    stage0_pure_sides: frozenset[str] = frozenset()
    # Non-empty = new buys are switched off (a buy guard tripped or the operator turned buying off); the text
    # says why. Exits (take-profit / stop-loss) never go through the risk manager, so they keep running.
    buys_blocked: str = ""
    # The losing results of today added up (<= 0), which is what the daily loss limit looks at: a win never pays a
    # loss back. None = not given, the limit falls back to daily_pnl.
    daily_loss: float | None = None

    @property
    def limit_loss(self) -> float:
        return self.daily_pnl if self.daily_loss is None else self.daily_loss


class RiskManager:
    @staticmethod
    def _check_stage_chain(signal: Signal, ctx: RiskContext, config: RuntimeSettings) -> RiskDecision | None:
        """Entry timing per stage (always on). Stages are independent: no stage needs another one.

        * stage 1: can only buy while MORE than stage_end_seconds(1) remain, i.e. until stage 2 starts
          (stage2_seconds, default 50). Stage 2 takes over from there.
        * stage 2 and stage 3: buy whenever their own rules (time, ask, price gap, ...) are met,
          whether or not stage 1 (or 2) bought or was stopped out.
        """
        if signal.stage == 1:
            stage1_end = config.stage_end_seconds(1)
            if not ctx.stage1_bought and stage1_end > 0 and ctx.remaining_seconds <= stage1_end:
                return RiskDecision(
                    False,
                    "stage1_missed",
                    f"stage 1 did not buy before the last {stage1_end:g}s; stage 1 is off this market",
                )
        return None

    @staticmethod
    def _check_price_gap(signal: Signal, ctx: RiskContext, config: RuntimeSettings) -> RiskDecision | None:
        """Buy only when BTC is already >= min_price_gap_usd beyond the price to beat, in the
        direction being bought (UP above it, DOWN below it). Fails closed without price data."""
        if signal.stage == 0:
            min_gap = config.stage0_min_gap_for(signal.best_ask)  # expensive buys have their own, lower gap
        else:
            min_gap = {
                2: config.stage2_min_price_gap_usd,
                3: config.stage3_min_price_gap_usd,
            }.get(signal.stage, config.min_price_gap_usd)
        if min_gap <= 0:
            return None
        if ctx.btc_price is None or ctx.price_to_beat is None:
            return RiskDecision(
                False,
                "price_gap_unavailable",
                ctx.price_gap_issue or "BTC price or price to beat is unavailable",
            )
        move = ctx.btc_price - ctx.price_to_beat
        directional = move if signal.side == "UP" else -move
        if directional + 1e-9 < min_gap:
            return RiskDecision(
                False,
                "price_gap_too_small",
                f"BTC {ctx.btc_price:.2f} is {move:+.2f} from price to beat {ctx.price_to_beat:.2f}; "
                f"stage {signal.stage} {signal.side} needs {min_gap:.2f} in its direction",
            )
        return None

    def check(self, signal: Signal, ctx: RiskContext, config: RuntimeSettings) -> RiskDecision:
        if ctx.kill_switch:
            return RiskDecision(False, "kill_switch", "emergency kill switch is active")
        if ctx.buys_blocked:
            return RiskDecision(False, "buys_off", ctx.buys_blocked)
        if not ctx.market_active:
            return RiskDecision(False, "market_inactive", "market is no longer active")
        if ctx.market_expired or ctx.remaining_seconds <= 0:
            return RiskDecision(False, "market_expired", "market window has expired")
        if not config.stage_enabled(signal.stage):
            return RiskDecision(
                False, f"stage{signal.stage}_disabled", f"stage {signal.stage} is switched off"
            )
        if signal.stage == 0:
            if not (config.stage0_end_seconds < ctx.remaining_seconds <= config.stage0_start_seconds):
                return RiskDecision(
                    False,
                    "outside_stage0_window",
                    f"stage 0 buys only between {config.stage0_start_seconds}s and "
                    f"{config.stage0_end_seconds}s left",
                )
        elif ctx.remaining_seconds > config.entry_window_seconds():
            return RiskDecision(False, "outside_stage1", "outside stage 1 trading window")
        if signal.book_age_ms > config.stale_data_max_age_ms:
            return RiskDecision(
                False, "stale_data", f"book age {signal.book_age_ms:.0f}ms exceeds limit"
            )
        if signal.stage == 0:
            if signal.best_ask + 1e-9 < config.stage0_min_ask:
                return RiskDecision(
                    False,
                    "stage0_ask_too_low",
                    f"ask {signal.best_ask:.3f} below the stage 0 minimum {config.stage0_min_ask:.3f}",
                )
            stage0_limit = config.stage0_max_ask_for(signal.best_ask)
            if signal.best_ask > stage0_limit + 1e-9:
                return RiskDecision(
                    False,
                    "stage0_ask_too_high",
                    f"ask {signal.best_ask:.3f} above the stage 0 limit {stage0_limit:.3f}",
                )
            if config.stage0_high_buy_too_early(signal.best_ask, ctx.remaining_seconds):
                return RiskDecision(
                    False,
                    "stage0_high_buy_too_early",
                    f"ask {signal.best_ask:.3f} is {config.stage0_high_buy_price:.2f} or more: "
                    f"stage 0 buys that only from {config.stage0_high_buy_opens_at():g}s left",
                )
        else:
            # each entry stage has its own ask threshold (stage 1 = stage1_threshold)
            stage_threshold = {
                2: config.stage2_threshold,
                3: config.stage3_threshold,
            }.get(signal.stage, config.stage1_threshold)
            if signal.best_ask + 1e-9 < stage_threshold:
                return RiskDecision(
                    False,
                    "below_threshold",
                    f"ask {signal.best_ask:.3f} below stage {signal.stage} threshold {stage_threshold:.3f}",
                )
            if signal.stage == 1 and signal.best_ask > config.stage1_max_ask + 1e-9:
                return RiskDecision(
                    False,
                    "stage1_max_ask_exceeded",
                    f"ask {signal.best_ask:.3f} above the stage 1 limit {config.stage1_max_ask:.3f}",
                )
            if signal.stage == 2 and signal.best_ask > config.stage2_max_ask + 1e-9:
                return RiskDecision(
                    False,
                    "stage2_max_ask_exceeded",
                    f"ask {signal.best_ask:.3f} above the stage 2 limit {config.stage2_max_ask:.3f}",
                )
            if signal.stage == 3 and signal.best_ask > config.stage3_max_ask + 1e-9:
                return RiskDecision(
                    False,
                    "stage3_max_ask_exceeded",
                    f"ask {signal.best_ask:.3f} above the stage 3 limit {config.stage3_max_ask:.3f}",
                )
            if signal.best_ask > config.max_execution_price + 1e-9:
                return RiskDecision(
                    False,
                    "max_execution_price_exceeded",
                    f"ask {signal.best_ask:.3f} above cap {config.max_execution_price:.3f}",
                )
        if signal.ask_size is None or signal.ask_size <= 0:
            return RiskDecision(False, "no_liquidity", "no ask size available at best price")
        if signal.stage in (2, 3):
            max_spread = config.stage2_max_spread if signal.stage == 2 else config.stage3_max_spread
            if max_spread > 0:
                # The stop-loss reads the bid but the buy pays the ask: a wide spread stops the shares out at once.
                if signal.best_bid is None:
                    return RiskDecision(
                        False, f"stage{signal.stage}_no_bid", "no bid in the book; the stop-loss could not exit"
                    )
                spread = signal.best_ask - signal.best_bid
                if spread > max_spread + 1e-9:
                    return RiskDecision(
                        False,
                        f"stage{signal.stage}_spread_too_wide",
                        f"spread {spread:.3f} (ask {signal.best_ask:.3f}, bid {signal.best_bid:.3f}) "
                        f"above the stage {signal.stage} limit {max_spread:.3f}",
                    )
        if signal.stage == 3 and config.stage3_min_stop_headroom > 0:
            # The stage 3 stop tightens as the market ends (5 % -> 3 % -> 2 %). Do not buy when the bid is already
            # at (or within the headroom of) the stop level that applies right now: it would be sold at once.
            stop_price = config.stop_loss_price_for(3, signal.best_ask, ctx.remaining_seconds)
            if stop_price is not None:
                if signal.best_bid is None:
                    return RiskDecision(False, "stage3_no_bid", "no bid in the book; the stop-loss could not exit")
                headroom = signal.best_bid - stop_price
                if headroom + 1e-9 < config.stage3_min_stop_headroom:
                    return RiskDecision(
                        False,
                        "stage3_stop_too_close",
                        f"bid {signal.best_bid:.3f} is only {headroom:.3f} above the stop-loss level "
                        f"{stop_price:.3f}; needs {config.stage3_min_stop_headroom:.3f}",
                    )
        chain = self._check_stage_chain(signal, ctx, config)
        if chain is not None:
            return chain
        gap = self._check_price_gap(signal, ctx, config)
        if gap is not None:
            return gap
        notional = config.trade_amount_usdc
        if ctx.account_balance + 1e-9 < notional:
            return RiskDecision(
                False,
                "insufficient_balance",
                f"balance {ctx.account_balance:.2f} < trade amount {notional:.2f}",
            )
        if config.max_daily_loss > 0 and ctx.limit_loss <= -config.max_daily_loss + 1e-9:
            return RiskDecision(
                False, "daily_loss_limit", f"losses today {ctx.limit_loss:.2f} hit stop loss"
            )
        if config.daily_profit_target > 0 and ctx.daily_pnl >= config.daily_profit_target - 1e-9:
            return RiskDecision(
                False, "daily_profit_target", f"daily pnl {ctx.daily_pnl:.2f} hit target"
            )
        if ctx.trades_today >= config.max_trades_per_day:
            return RiskDecision(False, "max_trades_per_day", "daily trade cap reached")
        exposed_sides = ctx.exposed_sides
        open_positions = ctx.open_positions
        if signal.stage != 0 and ctx.stage0_pure_sides:
            # a pure Stage 0 holding belongs to its own take-profit system
            if any(side != signal.side for side in ctx.stage0_pure_sides):
                # a Stage 0 holding on the other side: never hold UP and DOWN of one market at the same time
                return RiskDecision(
                    False,
                    "opposite_side_held",
                    f"stage 0 holds {'/'.join(sorted(ctx.stage0_pure_sides))}; stage {signal.stage} "
                    f"does not buy {signal.side} against it",
                )
            exposed_sides = exposed_sides - ctx.stage0_pure_sides
            open_positions -= len(ctx.stage0_pure_sides & ctx.exposed_sides)
        add_on = signal.stage > 1 and signal.side in exposed_sides
        if open_positions >= config.max_open_positions and not add_on:
            return RiskDecision(False, "max_open_positions", "maximum open positions reached")
        return RiskDecision(True, "approved", "all risk checks passed")

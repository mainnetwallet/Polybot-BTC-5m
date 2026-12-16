from __future__ import annotations

import asyncio
import logging
import math
import re
import time
import uuid
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app import clock
from app.config.runtime import SettingsService
from app.config.settings import Settings
from app.database.models import Order, Position, TriggerEvent
from app.database.session import session_scope
from app.execution.base import ExecutionEngine, ExecutionReport, FillPart, OrderRequest, SellRequest
from app.market_data.book import OrderBook
from app.market_discovery.types import MarketInfo
from app.monitoring.logs import LogService
from app.portfolio.service import AUTO_STAGE, AUTO_TAG, TAP_STAGE, TAP_TAG, Portfolio
from app.risk_manager.manager import RiskContext, RiskManager
from app.strategy.types import Signal, StrategyEvaluation

logger = logging.getLogger(__name__)

ACTIVE_STATUSES = ("PENDING", "SUBMITTED", "PARTIALLY_FILLED")


def _book_top_asks(book: OrderBook | None, n: int = 3) -> dict | None:
    """Cheapest ``n`` ask levels plus book age, for failed-order diagnostics."""
    if book is None:
        return None
    levels = [[price, size] for price, size in book.level_prices()[:n]]
    return {"asks": levels, "age_ms": round(book.age_ms()) if book.updated_at_ms else None}
ExecutorProvider = Callable[[str], ExecutionEngine]
SubmissionAllowed = Callable[[str], bool]
_STAGE_SUFFIX = re.compile(r":s(\d+)$")
_SELL_STAGE = re.compile(r":s(\d+):sell:")
# Stage 0 take-profit SELL orders carry this marker in their order key.
_SELL_MARK = ":sell:"
# Fast sell attempts per exit (stage, kind) and market are capped by TIME, not by a fixed count:
# TAKE_PROFIT_RETRY_WINDOW_MS / EXIT_RETRY_GAP_MS tries (22 s / 10 ms = 2200), so changing the gap
# never shrinks the window. A take-profit that used them up stops (it can wait for settlement).
# A stop-loss never gives up: it only slows down to one try per STOP_LOSS_SLOW_GAP_MS, because an
# unsold losing position must not be left unprotected for the rest of the market.
TAKE_PROFIT_RETRY_WINDOW_MS = 22_000
STOP_LOSS_SLOW_GAP_MS = 1000
SELL_DUST = 0.01
# Entry stages whose shares are watched for an exit: stages 0-2 have a take-profit sell, and every
# stage (0-3) has a stop-loss sell (stage 3 has no take-profit, it is held to settlement otherwise).
EXIT_STAGES = (0, 1, 2, 3)
# Shares the operator can sell by hand: the stages plus the one-tap buys (TAP_STAGE). One-tap shares are
# NOT in EXIT_STAGES on purpose: no take-profit and no stop-loss ever touches them, they are held until
# the market settles or the operator sells them.
SELLABLE_STAGES = EXIT_STAGES + (TAP_STAGE,)
# One-tap buy: any second tap inside this window is ignored (double-click / double-tap guard).
TAP_COOLDOWN_S = 1.0
# Default floor of the one-tap buy: a side whose best ask is below it (40 cents) cannot be tapped. A share that cheap is
# a market that has already gone the other way, and a stray tap on it would still be a real buy. The owner can change
# the floor in the One-tap settings (dashboard / app); the client sends it with every tap as `min_ask`, and this
# number is what applies when it sends none (`tap.min_ask` of the state snapshot is the default shown there).
TAP_MIN_ASK = 0.40
# Worst price of a one-tap buy: this many ticks above the ask it was shown at, never above TAP_MAX_PRICE.
TAP_SLIPPAGE_TICKS = 2
TAP_MAX_PRICE = 0.99
# Worst acceptable price of a stop-loss sell: it is a market sell, the exit must not be refused
# because the bid keeps falling (the take-profit sell, by contrast, never sells below its price).
STOP_LOSS_FLOOR = 0.01
SELL_TICK = 0.01  # price tick used for the take-profit floor tolerance


def _floor_shares(size: float) -> float:
    """Whole cents of a share, rounded down: a SELL must never ask for more than is held."""
    return math.floor(round(size * 100, 6) + 1e-9) / 100


@dataclass
class Stage0Holding:
    """Shares bought by stage 0 (or stage 1/2/3, see `stage`) in one market that have not been sold yet."""

    side: str
    token_id: str
    size: float
    sell_in_flight: bool = False
    cost: float | None = None  # average price paid per share (decides the take-profit tier and the stop-loss)
    stage: int = 0  # which entry stage bought these shares (0, 1, 2 or 3)


@dataclass
class OrderResult:
    order_id: int | None
    side: str
    status: str
    reason: str
    filled_size: float = 0.0
    avg_price: float | None = None
    latency_ms: float | None = None
    exchange_order_id: str | None = None
    error: str | None = None

    def as_dict(self) -> dict:
        return {
            "order_id": self.order_id,
            "side": self.side,
            "status": self.status,
            "reason": self.reason,
            "filled_size": self.filled_size,
            "avg_price": self.avg_price,
            "latency_ms": self.latency_ms,
            "exchange_order_id": self.exchange_order_id,
            "error": self.error,
        }


class OrderManager:
    def __init__(
        self,
        settings: Settings,
        runtime: SettingsService,
        portfolio: Portfolio,
        risk: RiskManager,
        executor_provider: ExecutorProvider,
        logs: LogService,
        submission_allowed: SubmissionAllowed | None = None,
        manual_submission_allowed: SubmissionAllowed | None = None,
    ) -> None:
        self._settings = settings
        self._runtime = runtime
        self._portfolio = portfolio
        self._risk = risk
        self._executor_provider = executor_provider
        self._logs = logs
        self._submission_allowed = submission_allowed or (lambda _mode: True)
        # One-tap buys and limit buys (manual) do not need the strategy to be running
        self._manual_submission_allowed = manual_submission_allowed or self._submission_allowed
        self._lock = asyncio.Lock()
        # One lock per exit stage: a stop-loss must not queue behind an entry order (self._lock)
        # or behind another stage's sell that is still waiting for the exchange.
        self._exit_locks: dict[int, asyncio.Lock] = {stage: asyncio.Lock() for stage in SELLABLE_STAGES + (AUTO_STAGE,)}
        # Auto Trade has its own lock and cache; it is in no "sell all" scope of the other systems
        self._auto_lock = asyncio.Lock()
        self._auto_holdings: dict[tuple[str, str], Stage0Holding | None] = {}
        # One-tap buys have their own lock and cooldown: they never wait for (or block) a strategy entry.
        self._tap_lock = asyncio.Lock()
        self._tap_last_s = 0.0
        self._tap_seen: OrderedDict[str, None] = OrderedDict()
        self._tap_holdings: dict[tuple[str, str], Stage0Holding | None] = {}
        # One-tap shares of one side that are known exactly (a fully filled tap buy, loaded in the background):
        # a manual sell takes it (once) instead of reading the database before it sends the order.
        self._tap_ready: dict[tuple[str, str, str], Stage0Holding] = {}
        self._background_tasks: set[asyncio.Future] = set()
        self._tap_gen: dict[tuple[str, str, str], int] = {}
        self._trigger_seen: set[tuple[str, str, str, int]] = set()
        self._trigger_market: str | None = None
        self._retry_after: dict[int, float] = {}
        self._max_attempts = settings.entry_max_attempts
        self._stage0_max_attempts = max(settings.stage0_entry_max_attempts, settings.entry_max_attempts)
        self._retry_gap_ms = settings.entry_retry_gap_ms
        self._exit_retry_gap_ms = settings.exit_retry_gap_ms
        self._attempts: dict[str, int] = {}
        self._last_attempt_ms: dict[str, int] = {}
        # (mode, market) -> seconds remaining when stage 1 last got an accepted order (stage chain)
        self._background_writes: set[asyncio.Task] = set()
        # (mode, market) -> stage 0 shares still held; absent = not loaded from the database yet
        self._stage0_holdings: dict[tuple[str, str], Stage0Holding | None] = {}
        # same for the shares stage 1 bought (stage 1 take-profit sells)
        self._stage1_holdings: dict[tuple[str, str], Stage0Holding | None] = {}
        self._stage2_holdings: dict[tuple[str, str], Stage0Holding | None] = {}
        self._stage3_holdings: dict[tuple[str, str], Stage0Holding | None] = {}
        # (mode, market, stage, kind) with kind = take_profit | stop_loss: a take-profit that ran out of
        # attempts must not also lock the stop-loss of the same shares
        self._sell_attempts: dict[tuple[str, str, int, str], int] = {}
        self._last_sell_ms: dict[tuple[str, str, int, str], int] = {}
        # (mode, market) pairs where stage 0 already got an accepted buy (it buys once per market)
        self._stage0_bought: set[tuple[str, str]] = set()
        # (mode, market) pairs with a partly filled paper BUY that may still be topped up. The bot builds
        # a risk context for them even when no new signal fires, so the top-up can be checked.
        self._partial_pending: set[tuple[str, str]] = set()

    def _holdings(self, stage: int) -> dict[tuple[str, str], Stage0Holding | None]:
        if stage == TAP_STAGE:
            return self._tap_holdings
        if stage == AUTO_STAGE:
            return self._auto_holdings
        if stage == 1:
            return self._stage1_holdings
        if stage == 2:
            return self._stage2_holdings
        if stage == 3:
            return self._stage3_holdings
        return self._stage0_holdings

    def _drop_holdings(self, mode: str, market_id: str) -> None:
        """Forget what is cached as held so the next exit pass reloads it from the database."""
        for stage in EXIT_STAGES:
            self._holdings(stage).pop((mode, market_id), None)

    def _schedule_trigger(self, signal: Signal, decision: str, reason: str, mode: str) -> None:
        async def persist_then_publish() -> None:
            await asyncio.to_thread(self._persist_trigger, signal, decision, reason)
            self._logs.log(
                "INFO" if decision == "submitted" else "WARNING",
                "trigger",
                f"{'S' + str(signal.stage) + ' ' if signal.stage != 1 else ''}"
                f"{signal.side} ask {signal.best_ask:.3f} {'<=' if signal.stage == 0 else '>='} "
                f"{signal.threshold:.2f} -> {decision}",
                payload={
                    "market_id": signal.market_id,
                    "side": signal.side,
                    "stage": signal.stage,
                    "best_ask": signal.best_ask,
                    "ask_size": signal.ask_size,
                    "remaining_seconds": signal.remaining_seconds,
                    "decision": decision,
                    "reason": reason,
                },
                mode=mode,
            )

        task = asyncio.create_task(persist_then_publish())
        self._background_writes.add(task)
        task.add_done_callback(self._background_writes.discard)

    async def close(self) -> None:
        if self._background_writes:
            await asyncio.gather(*self._background_writes, return_exceptions=True)

    async def wait_for_submissions(self) -> None:
        """Drain event handlers already inside the serialized submission path."""
        async with self._lock:
            pass

    # ------------------------------------------------------------------
    def _choose(self, signals: list[Signal], policy: str) -> Signal | None:
        if not signals:
            return None
        if policy == "block_both" and len(signals) > 1:
            return None
        if policy == "down_first":
            order = {"DOWN": 0, "UP": 1}
        elif policy == "highest_ask":
            best = max(signals, key=lambda s: (s.best_ask, 1 if s.side == "UP" else 0))
            return best
        else:  # up_first default
            order = {"UP": 0, "DOWN": 1}
        return sorted(signals, key=lambda s: order.get(s.side, 9))[0]

    def _order_key(self, mode: str, signal: Signal, policy: str) -> str:
        # Stage 1 keeps the historical key; add-on stages get their own suffix so every
        # stage has exactly one order row per market (a failed row is reset and retried).
        suffix = f":s{signal.stage}" if signal.stage != 1 else ""
        if policy == "one_per_side":
            return f"{mode}:{signal.market_id}:{signal.side}{suffix}"
        if policy == "allow":
            return f"{mode}:{signal.market_id}:{signal.side}:{signal.observed_at_ms // 1000}{suffix}"
        return f"{mode}:{signal.market_id}{suffix}"

    @staticmethod
    def _key_stage(order_key: str | None) -> int:
        if _SELL_MARK in (order_key or ""):
            match = _SELL_STAGE.search(order_key or "")
            return int(match.group(1)) if match else 0  # sell keys end in :sN:sell:<id> (stage 0-3); a sell key without the marker counts as stage 0
        match = _STAGE_SUFFIX.search(order_key or "")
        return int(match.group(1)) if match else 1

    @staticmethod
    def _key_action(order_key: str | None) -> str:
        return "SELL" if _SELL_MARK in (order_key or "") else "BUY"

    def _log_trigger_once(self, signal: Signal, decision: str, reason: str, mode: str) -> None:
        if self._trigger_market != signal.market_id:
            self._trigger_market = signal.market_id
            self._trigger_seen.clear()
        key = (signal.market_id, signal.side, decision, signal.stage)
        if key in self._trigger_seen:
            return
        self._trigger_seen.add(key)
        self._schedule_trigger(signal, decision, reason, mode)

    @staticmethod
    def _persist_trigger(signal: Signal, decision: str, reason: str) -> None:
        try:
            with session_scope() as session:
                session.add(
                    TriggerEvent(
                        market_id=signal.market_id,
                        side=signal.side,
                        best_ask=signal.best_ask,
                        ask_size=signal.ask_size,
                        remaining_seconds=signal.remaining_seconds,
                        threshold=signal.threshold,
                        triggered=True,
                        decision=decision,
                        reason=reason,
                    )
                )
        except Exception:
            logger.exception("trigger event persistence failed")

    # ------------------------------------------------------------------
    async def handle_event(
        self,
        market: MarketInfo,
        evaluation: StrategyEvaluation,
        books: dict[str, OrderBook],
        mode: str,
        ctx: RiskContext | None,
    ) -> list[OrderResult]:
        config = self._runtime.get()
        async with self._lock:
            if not self._submission_allowed(mode):
                return [
                    OrderResult(None, signal.side, "BLOCKED", "bot_not_accepting_orders")
                    for signal in evaluation.signals
                ]

            if mode == "paper":
                await self._retry_partial_orders(market, books, mode, config, ctx)

            if not evaluation.signals or ctx is None:
                return []

            by_stage: dict[int, list[Signal]] = {}
            for signal in evaluation.signals:
                by_stage.setdefault(signal.stage, []).append(signal)

            results: list[OrderResult] = []
            # Stages are independent entries: each resolves its own UP/DOWN conflict and
            # gets its own order, in stage order.
            for stage in sorted(by_stage):
                stage_signals = by_stage[stage]
                chosen = self._choose(stage_signals, config.conflict_policy)
                for signal in stage_signals:
                    if chosen is None:
                        self._log_trigger_once(signal, "blocked_conflict", "both sides qualified; policy block_both", mode)
                        results.append(OrderResult(None, signal.side, "BLOCKED", "conflict_blocked"))
                        continue
                    if signal is not chosen:
                        self._log_trigger_once(signal, "skipped_conflict", f"conflict policy {config.conflict_policy}", mode)
                        results.append(OrderResult(None, signal.side, "SKIPPED", "conflict_not_selected"))
                        continue
                    result = await self._submit(market, signal, books, mode, ctx, config)
                    results.append(result)
                    if signal.stage == 1 and result.status not in {
                        "REJECTED", "CANCELED", "BLOCKED", "SKIPPED"
                    }:
                        # later stages in this same pass see that stage 1 just bought
                        ctx = replace(ctx, stage1_bought=True)
        return results

    async def _submit(
        self,
        market: MarketInfo,
        signal: Signal,
        books: dict[str, OrderBook],
        mode: str,
        ctx: RiskContext,
        config,
    ) -> OrderResult:
        if market.remaining_seconds() <= 0:
            self._log_trigger_once(signal, "blocked_expired", "market expired before submission", mode)
            return OrderResult(None, signal.side, "BLOCKED", "market_expired")

        key = self._order_key(mode, signal, config.duplicate_policy)
        decision = self._risk.check(signal, ctx, config)
        if not decision.approved:
            self._log_trigger_once(signal, f"blocked_{decision.reason}", decision.detail, mode)
            return OrderResult(None, signal.side, "BLOCKED", decision.reason)

        # Retry guard: a failed/cancelled entry is retried, but not in a tight loop and
        # not forever (every attempt is a real exchange order in live mode).
        attempts = self._attempts.get(key, 0)
        max_attempts = self._stage0_max_attempts if signal.stage == 0 else self._max_attempts
        if attempts >= max_attempts:
            self._log_trigger_once(
                signal, "blocked_max_attempts", f"{attempts} attempts used for this entry", mode
            )
            return OrderResult(None, signal.side, "BLOCKED", "max_attempts")
        now_ms = clock.now_ms()
        if now_ms - self._last_attempt_ms.get(key, 0) < self._retry_gap_ms:
            return OrderResult(None, signal.side, "SKIPPED", "retry_cooldown")

        order_id, blocker_id, blocker_status = await asyncio.to_thread(
            self._reserve_order, mode, market, signal, key, config
        )
        if blocker_id is not None:
            reason = f"duplicate blocked by order #{blocker_id} ({blocker_status})"
            self._log_trigger_once(signal, "blocked_duplicate", reason, mode)
            return OrderResult(blocker_id, signal.side, "BLOCKED", "duplicate")
        if order_id is None:
            self._log_trigger_once(signal, "blocked_duplicate", "idempotency key already active", mode)
            return OrderResult(None, signal.side, "BLOCKED", "duplicate")

        if not self._submission_allowed(mode):
            await asyncio.to_thread(self._mark_not_submitted, order_id)
            return OrderResult(order_id, signal.side, "BLOCKED", "bot_not_accepting_orders")

        if len(self._attempts) > 500:  # keys are per market; drop old markets
            self._attempts.clear()
            self._last_attempt_ms.clear()
        self._attempts[key] = attempts + 1
        self._last_attempt_ms[key] = now_ms

        request = OrderRequest(
            order_key=key,
            client_order_id=f"ord-{uuid.uuid4().hex[:20]}",
            market_id=market.market_id,
            side=signal.side,
            token_id=signal.token_id,
            notional=config.trade_amount_usdc,
            # stage 0 never pays more than its own ask limit
            max_price=config.stage0_max_ask_for(signal.best_ask) if signal.stage == 0 else config.max_buy_price_for_stage(signal.stage),
            observed_at_ms=signal.observed_at_ms,
            asset_version=market.asset_version,
        )

        self._logs.log(
            "INFO",
            "order_submit",
            f"{'S0 ' if signal.stage == 0 else ''}marketable BUY {signal.side} "
            f"{config.trade_amount_usdc:.2f} USDC at ask {signal.best_ask:.3f}",
            payload={
                "market_id": market.market_id,
                "side": signal.side,
                "best_ask": signal.best_ask,
                "notional": config.trade_amount_usdc,
                "max_price": request.max_price,
                "mode": mode,
                "order_key": key,
            },
            mode=mode,
        )

        book_before = _book_top_asks(books.get(signal.token_id))
        report: ExecutionReport
        try:
            executor = self._executor_provider(mode)
            report = await executor.place_buy(request)
        except Exception as exc:
            logger.error("executor raised (%s)", type(exc).__name__)
            report = ExecutionReport(
                status="SUBMITTED" if mode == "live" else "REJECTED",
                error=(
                    "order submission outcome is unknown; reconcile before retrying"
                    if mode == "live"
                    else f"{type(exc).__name__}: {exc}"
                ),
            )

        result = await asyncio.to_thread(self._finalize_order, order_id, report, signal, mode)
        if mode == "paper" and result.status == "PARTIALLY_FILLED":
            self._partial_pending.add((mode, market.market_id))
        if signal.stage in (1, 2, 3):
            self._holdings(signal.stage).pop((mode, market.market_id), None)  # reload what is held
        if signal.stage == 0:
            self._stage0_holdings.pop((mode, market.market_id), None)  # reload what is held
            if result.status not in {"REJECTED", "CANCELED"}:
                if len(self._stage0_bought) > 500:
                    self._stage0_bought.clear()
                self._stage0_bought.add((mode, market.market_id))
        if result.status not in {"REJECTED", "CANCELED"}:
            # accepted/filled: the cooldown and attempt cap only apply to failed entries
            self._attempts.pop(key, None)
            self._last_attempt_ms.pop(key, None)
        self._record_order_result(
            result,
            report,
            signal,
            mode,
            diagnostics={
                "book_at_submit": book_before,
                "book_after": _book_top_asks(books.get(signal.token_id)),
                "max_price": request.max_price,
                "stage": signal.stage,
                "remaining_seconds": signal.remaining_seconds,
                "attempt": attempts + 1,
            },
        )
        return result

    def _find_duplicate(self, session, mode: str, signal: Signal, policy: str) -> Order | None:
        query = select(Order).where(Order.mode == mode, Order.market_id == signal.market_id)
        if policy in {"one_per_market", "one_per_side"}:
            if policy == "one_per_side":
                query = query.where(Order.side == signal.side)
            orders = session.execute(query).scalars().all()
            for order in orders:
                # each entry stage has its own one-order allowance (take-profit sells are not entries)
                if _SELL_MARK in (order.order_key or "") or self._key_stage(order.order_key) != signal.stage:
                    continue
                if order.status in ACTIVE_STATUSES or order.status == "FILLED" or order.filled_size > 0:
                    return order
            return None
        orders = session.execute(query.where(Order.status.in_(ACTIVE_STATUSES))).scalars().all()
        orders = [o for o in orders if self._key_stage(o.order_key) not in (TAP_STAGE, AUTO_STAGE)]  # one-tap orders are not strategy entries
        return orders[0] if orders else None

    def _reserve_order(
        self, mode: str, market: MarketInfo, signal: Signal, key: str, config
    ) -> tuple[int | None, int | None, str | None]:
        try:
            with session_scope() as session:
                blocker = self._find_duplicate(session, mode, signal, config.duplicate_policy)
                if blocker is not None:
                    return None, blocker.id, blocker.status
                existing = session.execute(
                    select(Order).where(Order.order_key == key)
                ).scalar_one_or_none()
                if existing is not None:
                    if existing.status in ACTIVE_STATUSES or existing.filled_size > 0:
                        return None, None, None
                    existing.status = "PENDING"
                    existing.requested_price = signal.best_ask
                    existing.submitted_price = None
                    existing.error = None
                    existing.reason = ""
                    existing.latency_ms = None
                    existing.route = None
                    session.flush()
                    return existing.id, None, None
                order = Order(
                    order_key=key,
                    client_order_id=f"ord-{uuid.uuid4().hex[:20]}",
                    mode=mode,
                    market_id=market.market_id,
                    side=signal.side,
                    token_id=signal.token_id,
                    status="PENDING",
                    requested_notional=config.trade_amount_usdc,
                    requested_price=signal.best_ask,
                )
                session.add(order)
                session.flush()
                return order.id, None, None
        except IntegrityError:
            return None, None, None

    @staticmethod
    def _mark_not_submitted(order_id: int) -> None:
        with session_scope() as session:
            order = session.get(Order, order_id)
            if order is not None and order.status == "PENDING":
                order.status = "CANCELED"
                order.error = "bot halted before exchange submission"

    def _finalize_order(
        self, order_id: int, report: ExecutionReport, signal: Signal, mode: str
    ) -> OrderResult:
        with session_scope() as session:
            order = session.get(Order, order_id)
            if order is None:
                return OrderResult(None, signal.side, "REJECTED", "missing_order")
            previous_size = order.filled_size
            previous_cost = (order.avg_fill_price or 0.0) * previous_size
            order.status = report.status
            order.filled_size = round(previous_size + report.filled_size, 10)
            if report.filled_size > 0 and report.avg_price:
                new_cost = previous_cost + report.filled_size * report.avg_price
                order.avg_fill_price = (
                    round(new_cost / order.filled_size, 8) if order.filled_size > 0 else None
                )
            order.fee = round(order.fee + report.fee, 10)
            order.submitted_price = report.submitted_price or order.submitted_price
            order.exchange_order_id = report.exchange_order_id or order.exchange_order_id
            if order.latency_ms is None:
                order.latency_ms = report.latency_ms
            order.route = report.route or order.route
            order.error = report.error
            order.reason = signal.reason if hasattr(signal, "reason") else ""

            self._portfolio.apply_report(session, mode, order, report)
            result = OrderResult(
                order.id,
                signal.side,
                order.status,
                "submitted",
                order.filled_size,
                order.avg_fill_price,
                order.latency_ms,
                order.exchange_order_id,
                order.error,
            )
            session.flush()

        return result

    def _record_order_result(
        self,
        result: OrderResult,
        report: ExecutionReport,
        signal: Signal,
        mode: str,
        diagnostics: dict | None = None,
    ) -> None:
        decision = "submitted" if result.status in {"SUBMITTED", "PARTIALLY_FILLED", "FILLED"} else f"failed_{result.status.lower()}"
        self._log_trigger_once(signal, decision, f"order {result.status}", mode)
        if report.fills:
            self._logs.log(
                "INFO",
                "fill",
                f"filled {report.filled_size:.4f} shares @ {report.avg_price or 0:.4f}",
                payload={
                    "order_id": result.order_id,
                    "filled_size": result.filled_size,
                    "avg_price": result.avg_price,
                    "latency_ms": result.latency_ms,
                    "exchange_order_id": result.exchange_order_id,
                },
                mode=mode,
            )
        if report.error or report.status == "REJECTED":
            self._logs.log(
                "ERROR",
                "error",
                f"order {report.status}: {report.error or 'rejected'}",
                payload={
                    "order_id": result.order_id,
                    "side": signal.side,
                    "signal_ask": signal.best_ask,
                    "latency_ms": report.latency_ms,
                    "exchange_response": report.raw,
                    **(diagnostics or {}),
                },
                mode=mode,
            )

    # ------------------------------------------------------------------
    async def _retry_partial_orders(
        self,
        market: MarketInfo,
        books: dict[str, OrderBook],
        mode: str,
        config,
        ctx: RiskContext | None = None,
    ) -> None:
        if market.remaining_seconds() <= 0:
            return
        pending = await asyncio.to_thread(self._partial_order_candidates, market.market_id, mode)
        if not pending:
            self._partial_pending.discard((mode, market.market_id))

        for order_id, side, filled_size, avg_fill_price, requested_notional, order_key in pending:
            now_ms = clock.now_ms()
            last = self._retry_after.get(order_id, 0.0)
            if now_ms - last < 500:
                continue
            stage = self._key_stage(order_key)
            if not config.stage_enabled(stage):
                continue  # a stage that was switched off stops topping up its buys
            max_price = config.max_buy_price_for_stage(stage)
            if stage == 0:
                remaining_s = market.remaining_seconds()
                if not (config.stage0_enabled and config.stage0_end_seconds < remaining_s <= config.stage0_start_seconds):
                    continue  # stage 0 stops buying when its window is over
            book = books.get(market.token_for(side))
            if book is None or book.best_ask is None or book.ask_size is None or book.ask_size <= 0:
                continue
            if stage == 0:
                # stage 0 uses its tiered limit (never above max_execution_price)
                max_price = config.stage0_max_ask_for(book.best_ask)
            if book.best_ask > max_price + 1e-9:
                continue
            if stage == 0 and book.best_ask + 1e-9 < config.stage0_min_ask:
                continue
            if stage == 0 and config.stage0_high_buy_too_early(book.best_ask, market.remaining_seconds()):
                continue
            if not self._topup_allowed(stage, side, book, market, config, ctx):
                continue  # a top-up is a buy: it needs the same entry rules as the original signal
            spent = filled_size * avg_fill_price
            remaining = requested_notional - spent
            if remaining <= 0.01:
                continue
            self._retry_after[order_id] = now_ms
            request = OrderRequest(
                order_key=f"retry:{order_id}",
                client_order_id=f"retry-{uuid.uuid4().hex[:16]}",
                market_id=market.market_id,
                side=side,
                token_id=market.token_for(side),
                notional=round(remaining, 8),
                max_price=max_price,
                observed_at_ms=now_ms,
                    asset_version=market.asset_version,
            )
            try:
                report = await self._executor_provider(mode).place_buy(request)
            except Exception as exc:
                logger.warning("partial retry failed (%s)", type(exc).__name__)
                continue
            if not report.fills:
                continue
            await asyncio.to_thread(self._apply_partial_retry, order_id, report, mode)
            if stage in EXIT_STAGES:
                self._holdings(stage).pop((mode, market.market_id), None)
            self._logs.log(
                "INFO",
                "fill",
                f"partial retry filled {report.filled_size:.4f} @ {report.avg_price or 0:.4f}",
                payload={"order_id": order_id, "side": side, "status": report.status},
                mode=mode,
            )

    def _topup_allowed(
        self, stage: int, side: str, book: OrderBook, market: MarketInfo, config, ctx: RiskContext | None
    ) -> bool:
        """Entry rules a partial-fill top-up (paper mode) must still meet, for stages 0-3.

        The top-up is another buy, so it needs what the first buy needed:
        * stages 1-3: still inside the stage's own time window and the ask at or above its threshold
          (stage 0 has its own window / ask-range checks in the caller);
        * the BTC price gap still in this side's direction. It fails closed: no risk context, no top-up;
        * with a risk context: no kill switch and no daily loss / profit limit reached.
        """
        remaining_s = market.remaining_seconds()
        threshold = 0.0
        if stage in (1, 2, 3):
            start_s = {1: config.stage1_seconds, 2: config.stage2_seconds, 3: config.stage3_seconds}[stage]
            if not (config.stage_end_seconds(stage) < remaining_s <= start_s):
                return False
            threshold = {2: config.stage2_threshold, 3: config.stage3_threshold}.get(stage, config.stage1_threshold)
            if book.best_ask is None or book.best_ask + 1e-9 < threshold:
                return False
        if stage == 0:
            min_gap = config.stage0_min_gap_for(book.best_ask)
        else:
            min_gap = {
                2: config.stage2_min_price_gap_usd,
                3: config.stage3_min_price_gap_usd,
            }.get(stage, config.min_price_gap_usd)
        if min_gap > 0 and ctx is None:
            return False
        if ctx is not None:
            if ctx.kill_switch:
                return False
            if ctx.buys_blocked:
                return False  # buying is switched off (buy guard tripped / operator): no top-ups either
            if config.max_daily_loss > 0 and ctx.limit_loss <= -config.max_daily_loss + 1e-9:
                return False
            if config.daily_profit_target > 0 and ctx.daily_pnl >= config.daily_profit_target - 1e-9:
                return False
        if min_gap <= 0:
            return True
        probe = Signal(
            market_id=market.market_id,
            side=side,
            token_id=market.token_for(side),
            best_ask=book.best_ask,
            ask_size=book.ask_size,
            remaining_seconds=remaining_s,
            threshold=threshold,
            observed_at_ms=clock.now_ms(),
            book_age_ms=book.age_ms(),
            stage=stage,
        )
        return self._risk._check_price_gap(probe, ctx, config) is None

    @staticmethod
    def _partial_order_candidates(market_id: str, mode: str) -> list[tuple[int, str, float, float, float, str]]:
        with session_scope() as session:
            orders = session.execute(
                select(Order).where(
                    Order.mode == mode,
                    Order.market_id == market_id,
                    Order.status == "PARTIALLY_FILLED",
                )
            ).scalars().all()
            return [
                (o.id, o.side, o.filled_size, o.avg_fill_price or 0.0, o.requested_notional, o.order_key)
                for o in orders
                if _SELL_MARK not in o.order_key  # a partly filled SELL must never be re-bought
                and OrderManager._key_stage(o.order_key) not in (TAP_STAGE, AUTO_STAGE)  # never topped up
            ]

    def _apply_partial_retry(self, order_id: int, report: ExecutionReport, mode: str) -> None:
        with session_scope() as session:
            order = session.get(Order, order_id)
            if order is None or order.status != "PARTIALLY_FILLED":
                return
            previous_size = order.filled_size
            previous_cost = (order.avg_fill_price or 0.0) * previous_size
            order.filled_size = round(previous_size + report.filled_size, 10)
            if report.avg_price and order.filled_size > 0:
                order.avg_fill_price = round(
                    (previous_cost + report.filled_size * report.avg_price) / order.filled_size, 8
                )
            order.fee = round(order.fee + report.fee, 10)
            order.status = report.status
            self._portfolio.apply_report(session, mode, order, report)

    # ------------------------------------------------------------------
    async def finalize_market(self, market_id: str, mode: str, reason: str = "market expired") -> int:
        if mode == "live":
            return await self.cancel_live_orders(market_id)
        closed = 0
        with session_scope() as session:
            orders = session.execute(
                select(Order).where(
                    Order.mode == mode,
                    Order.market_id == market_id,
                    Order.status.in_(ACTIVE_STATUSES),
                )
            ).scalars().all()
            for order in orders:
                order.status = "EXPIRED"
                order.reason = reason
                order.error = order.error or None
                closed += 1
        if closed:
            self._logs.log(
                "WARNING",
                "order",
                f"{closed} open order(s) expired: {reason}",
                payload={"market_id": market_id, "count": closed},
                mode=mode,
            )
        self._retry_after.clear()
        return closed

    async def cancel_live_orders(self, market_id: str | None = None) -> int:
        with session_scope() as session:
            query = select(Order).where(
                Order.mode == "live",
                Order.status.in_(ACTIVE_STATUSES),
                Order.exchange_order_id.is_not(None),
            )
            if market_id is not None:
                query = query.where(Order.market_id == market_id)
            orders = [(o.id, o.exchange_order_id) for o in session.execute(query).scalars().all()]

        engine = self._executor_provider("live")
        cancel_order = getattr(engine, "cancel_order", None)
        if not callable(cancel_order):
            return 0
        resolved = 0
        for order_id, exchange_id in orders:
            try:
                await cancel_order(exchange_id)
                await self.reconcile_live_order(order_id)
            except Exception as exc:
                logger.warning("live order cancellation/reconciliation failed (%s)", type(exc).__name__)
            with session_scope() as session:
                current = session.get(Order, order_id)
                if current is not None and current.status not in ACTIVE_STATUSES:
                    resolved += 1
        return resolved

    async def reconcile_live_order(self, order_id: int) -> None:
        with session_scope() as session:
            order = session.get(Order, order_id)
            if order is None or order.mode != "live" or not order.exchange_order_id:
                return
            exchange_id = order.exchange_order_id
            current_size = order.filled_size
            token_id = order.token_id
            current_price = order.avg_fill_price
            is_sell = self._key_action(order.order_key) == "SELL"
            order_stage = self._key_stage(order.order_key)
            order_market_id = order.market_id

        engine = self._executor_provider("live")
        payload = await getattr(engine, "fetch_order", lambda _id: None)(exchange_id)
        if not isinstance(payload, dict):
            return
        try:
            size_matched = float(payload.get("size_matched") or payload.get("sizeMatched") or 0)
        except (TypeError, ValueError):
            size_matched = 0.0
        raw_status = str(payload.get("status") or "").upper()

        delta = round(size_matched - current_size, 10)
        terminal = raw_status in {
            "CANCELED", "CANCELLED", "CANCELED_MARKET_RESOLVED", "EXPIRED", "INVALID", "MATCHED", "FILLED"
        }
        if delta <= 0 and not terminal:
            return

        delta_price = None
        if delta > 0:
            fetch_fill_price = getattr(engine, "fetch_fill_price", None)
            if not callable(fetch_fill_price):
                return
            cumulative_price = await fetch_fill_price(
                exchange_id, list(payload.get("associate_trades") or []), size_matched
            )
            if cumulative_price is None:
                return
            prior_cost = (current_price or 0.0) * current_size
            delta_price = (cumulative_price * size_matched - prior_cost) / delta
            if delta_price <= 0:
                return

        fee = 0.0
        estimate_fee = getattr(engine, "estimate_fee", None)
        if delta > 0 and callable(estimate_fee):
            fee = float(estimate_fee(token_id, delta, delta_price))
        total_size = round(current_size + max(0.0, delta), 10)
        if raw_status in {"MATCHED", "FILLED"}:
            next_status = "FILLED"
        elif raw_status in {
            "CANCELED", "CANCELLED", "CANCELED_MARKET_RESOLVED", "EXPIRED", "INVALID"
        }:
            next_status = "CANCELED"
        else:
            next_status = "PARTIALLY_FILLED" if total_size > 0 else "SUBMITTED"
        report = ExecutionReport(
            status=next_status,
            filled_size=max(0.0, delta),
            avg_price=delta_price,
            fee=fee,
            exchange_order_id=exchange_id,
            fills=[
                FillPart(
                    price=delta_price,
                    size=delta,
                    fee=fee,
                    exchange_trade_id=f"live-reconcile-{exchange_id}-{size_matched}",
                )
            ] if delta > 0 and delta_price is not None
            else [],
        )
        with session_scope() as session:
            order = session.get(Order, order_id)
            if order is None:
                return
            order.filled_size = round(current_size + max(0.0, delta), 10)
            order.fee = round(order.fee + fee, 10)
            if delta > 0 and delta_price is not None:
                order.avg_fill_price = round(
                    (((current_price or 0.0) * current_size) + delta_price * delta) / order.filled_size,
                    8,
                )
            order.status = next_status
            if is_sell:
                self._portfolio.apply_sell_report(
                    session, "live", order, report,
                    basis=self.stage0_basis(session, "live", order.market_id, order.side, order_stage),
                )
            else:
                self._portfolio.apply_report(session, "live", order, report)
        self._drop_holdings("live", order_market_id)  # reload what is still held
        if delta > 0:
            self._logs.log(
                "INFO",
                "fill",
                f"live reconciliation added {delta:.4f} shares",
                payload={"order_id": order_id, "exchange_order_id": exchange_id},
                mode="live",
            )

    def has_partial_pending(self, mode: str, market_id: str) -> bool:
        """True while a partly filled paper BUY of this market may still be topped up."""
        return (mode, market_id) in self._partial_pending

    @property
    def max_sell_attempts(self) -> int:
        """Fast sell tries per exit and market: the retry window divided by the gap between tries."""
        return max(1, TAKE_PROFIT_RETRY_WINDOW_MS // max(1, self._exit_retry_gap_ms))

    def reset_trigger_cache(self) -> None:
        self._partial_pending.clear()
        self._trigger_seen.clear()
        self._trigger_market = None
        self._retry_after.clear()
        self._stage0_holdings.clear()  # re-read from the database on the next event
        self._stage1_holdings.clear()
        self._stage2_holdings.clear()
        self._stage3_holdings.clear()
        self._tap_holdings.clear()
        self._auto_holdings.clear()
        self._tap_ready.clear()
        self._tap_gen.clear()
        if len(self._sell_attempts) > 500:
            self._sell_attempts.clear()
            self._last_sell_ms.clear()

    # ------------------------------------------------------------------
    # Stage 0 take-profit: sell what stage 0 bought once the best bid reaches the sell price
    # ------------------------------------------------------------------
    @staticmethod
    def stage0_holding_in_session(
        session,
        mode: str,
        market_id: str,
        stage: int = 0,
        side: str | None = None,
        *,
        orders: list | None = None,
        positions: dict | None = None,
    ) -> Stage0Holding | None:
        """`orders` (this mode + market) and `positions` ({(side, tag): open Position}) may be handed in when the
        caller already read them, so asking about several stages / sides costs no further queries."""
        if orders is None:
            orders = session.execute(
                select(Order).where(Order.mode == mode, Order.market_id == market_id)
            ).scalars().all()
        buys = [
            o for o in orders
            if o.order_key and _SELL_MARK not in o.order_key
            and OrderManager._key_stage(o.order_key) == stage and o.filled_size > 0
            # `side` given: look at that side only (the one-tap stage can hold UP and DOWN at once)
            and (side is None or o.side == side)
        ]
        if not buys:
            return None
        side, token_id = buys[0].side, buys[0].token_id
        sells = [
            o for o in orders
            if _SELL_MARK in (o.order_key or "") and o.side == side
            and OrderManager._key_stage(o.order_key) == stage
        ]
        held = sum(o.filled_size for o in buys if o.side == side) - sum(o.filled_size for o in sells)
        tag = {TAP_STAGE: TAP_TAG, AUTO_STAGE: AUTO_TAG}.get(stage, "")
        if positions is not None:
            position = positions.get((side, tag))
        else:
            position = session.execute(
                select(Position).where(
                    Position.mode == mode,
                    Position.market_id == market_id,
                    Position.side == side,
                    Position.tag == tag,
                )
            ).scalar_one_or_none()
        if position is None or position.status != "open":
            return None
        held = min(held, position.size)
        in_flight = any(o.status in ACTIVE_STATUSES for o in sells)
        if held < SELL_DUST and not in_flight:
            return None
        side_buys = [o for o in buys if o.side == side]
        bought = sum(o.filled_size for o in side_buys)
        # cost of the shares still held: buys already sold again (a one-tap buy can be sold and bought
        # anew in the same market) must not blend into the entry price
        avg = (
            OrderManager._held_avg_cost(side_buys, sells)
            if bought > 0 and all(o.avg_fill_price for o in side_buys)
            else None
        )
        cost = avg[0] if avg is not None else None
        return Stage0Holding(
            side=side, token_id=token_id, size=round(held, 10), sell_in_flight=in_flight,
            cost=cost, stage=stage,
        )

    @staticmethod
    def _held_avg_cost(buys: list, sells: list) -> tuple[float, float] | None:
        """(cost per share, buy fee per share) of the shares still held, oldest order first.

        Replays the buys and sells of one stage / side with the average-cost method (the same one the
        position row uses): a sale removes shares at the running average, so shares bought and sold earlier
        no longer weigh on the entry price of shares bought later. When everything was sold, the average
        just before the last sale is returned (that is the basis of that sale).
        """
        events = [(o.id or 0, 0, o) for o in buys] + [(o.id or 0, 1, o) for o in sells]
        events.sort(key=lambda e: (e[0], e[1]))
        shares = cost = fees = 0.0
        last: tuple[float, float] | None = None
        for _, is_sell, o in events:
            if is_sell:
                if shares <= 0:
                    continue
                sold = min(o.filled_size, shares)
                fraction = sold / shares
                cost -= cost * fraction
                fees -= fees * fraction
                shares -= sold
            else:
                shares += o.filled_size
                cost += o.filled_size * (o.avg_fill_price or 0.0)
                fees += o.fee or 0.0
            if shares > 1e-9:
                last = (cost / shares, fees / shares)
        return last

    @staticmethod
    def stage0_basis(
        session, mode: str, market_id: str, side: str, stage: int = 0
    ) -> tuple[float, float] | None:
        """(cost per share, buy fee per share) of the shares `stage` still holds in this market/side."""
        orders = [
            o for o in session.execute(
                select(Order).where(Order.mode == mode, Order.market_id == market_id, Order.side == side)
            ).scalars().all()
            if o.order_key and OrderManager._key_stage(o.order_key) == stage
        ]
        buys = [o for o in orders if _SELL_MARK not in o.order_key and o.filled_size > 0]
        sells = [o for o in orders if _SELL_MARK in o.order_key and o.filled_size > 0]
        if not buys:
            return None
        return OrderManager._held_avg_cost(buys, sells)

    def load_stage0_holding(
        self, mode: str, market_id: str, stage: int = 0, side: str | None = None
    ) -> Stage0Holding | None:
        with session_scope() as session:
            return self.stage0_holding_in_session(session, mode, market_id, stage, side)

    def stage0_bought(self, mode: str, market_id: str) -> bool:
        return (mode, market_id) in self._stage0_bought

    def exit_check_needed(self, mode: str, market_id: str) -> bool:
        """False once we know nothing is held for stage 0 in this market (keeps the hot path cheap)."""
        key = (mode, market_id)
        return any(
            key not in holdings or holdings[key] is not None
            for holdings in (
                self._stage0_holdings,
                self._stage1_holdings,
                self._stage2_holdings,
                self._stage3_holdings,
            )
        )

    def has_stage0_holding(self, mode: str, market_id: str) -> bool:
        """True while a take-profit or stop-loss sell may still be due (stage 0, 1, 2 or 3 shares held)."""
        key = (mode, market_id)
        for later in (1, 2, 3):
            held = self._holdings(later).get(key)
            if held is not None and not held.sell_in_flight:
                return True
        if key not in self._stage0_holdings:
            # not loaded yet (e.g. right after the buy): keep the retry loop awake for this market
            return key in self._stage0_bought
        holding = self._stage0_holdings[key]
        return holding is not None and not holding.sell_in_flight

    async def handle_exits(
        self, market: MarketInfo, books: dict[str, OrderBook], mode: str, config
    ) -> list[OrderResult]:
        """Exit sells: take-profit for stage 0 (a percentage above the buy price by cost tier, capped at stage0_sell_cap_price),
        stage 1 (a percentage above cost up to stage1_sell_max_buy, otherwise stage1_sell_price_high) and stage 2
        (stage2_sell_price) shares, and a stop-loss (percent below the buy price) for the shares of every stage 0-3."""
        if market.remaining_seconds() <= 0:
            return []
        # Stages run side by side: a slow sell of one stage must not delay another stage's stop-loss.
        per_stage = await asyncio.gather(
            *(self._handle_stage_exit(market, books, mode, config, stage) for stage in EXIT_STAGES)
        )
        return [result for stage_results in per_stage for result in stage_results]

    # ------------------------------------------------------------------
    # One-tap buy: a manual market buy that is completely separate from the strategy stages
    # ------------------------------------------------------------------
    @dataclass(frozen=True)
    class _TapSignal:
        side: str
        reason: str = "one-tap buy"

    def _reserve_tap_order_once(
        self, mode: str, market: MarketInfo, side: str, token_id: str, key: str, notional: float, ask: float
    ) -> int:
        """Retry of the order row after a failed parallel write: reuse the row if that write did land."""
        with session_scope() as session:
            existing = session.execute(select(Order.id).where(Order.order_key == key)).scalar_one_or_none()
        if existing is not None:
            return existing
        return self._reserve_tap_order(mode, market, side, token_id, key, notional, ask)

    @staticmethod
    def _reserve_tap_order(
        mode: str, market: MarketInfo, side: str, token_id: str, key: str, notional: float, ask: float,
        reason: str = "one-tap buy",
    ) -> int:
        with session_scope() as session:
            order = Order(
                order_key=key,
                client_order_id=f"ord-{uuid.uuid4().hex[:20]}",
                mode=mode,
                market_id=market.market_id,
                side=side,
                token_id=token_id,
                status="PENDING",
                requested_notional=notional,
                requested_price=ask,
                reason=reason,
            )
            session.add(order)
            session.flush()
            return order.id

    async def tap_buy(
        self,
        market: MarketInfo,
        books: dict[str, OrderBook],
        mode: str,
        config,
        side: str,
        notional: float,
        request_id: str | None = None,
        min_ask: float | None = None,
        max_price_cap: float | None = None,
    ) -> OrderResult:
        """One tap = one market BUY of `notional` USDC on `side` at the best ask.

        It deliberately skips everything the strategy uses: stage windows, ask ranges, BTC gap, risk limits,
        duplicate / conflict policy, buy guards, take-profit and stop-loss. The shares carry the tap tag
        (stage 9, Position.tag "tap") and are held until the market settles or the operator sells them.

        Double tap guard: a second tap within TAP_COOLDOWN_S of an accepted one (any side, any size) is
        refused, a tap is refused while another one is still on its way, and a request id that was already
        seen is refused (a retried request over a bad connection cannot buy twice).

        `max_price_cap` is used by a limit buy: the buy is refused ("above_limit") while the best ask is above it,
        and the order's worst price is never above it, so a limit buy never pays more than its limit.

        A side whose best ask is below the floor cannot be bought with a tap at all. The floor is `min_ask` (the
        owner's One-tap setting, sent with the tap; 0 = none) or TAP_MIN_ASK (40 cents) when the client sends none.
        """
        if side not in ("UP", "DOWN"):
            return OrderResult(None, side, "BLOCKED", "bad_side")
        if market.remaining_seconds() <= 0:
            return OrderResult(None, side, "BLOCKED", "market_ended")
        if request_id:
            if request_id in self._tap_seen:
                return OrderResult(None, side, "BLOCKED", "duplicate_request")
        if self._tap_lock.locked():
            return OrderResult(None, side, "BLOCKED", "tap_in_flight")
        async with self._tap_lock:
            now_s = time.monotonic()
            if now_s - self._tap_last_s < TAP_COOLDOWN_S:
                return OrderResult(None, side, "BLOCKED", "tap_cooldown")
            if not self._manual_submission_allowed(mode):
                return OrderResult(None, side, "BLOCKED", "bot_not_accepting_orders")
            token_id = market.token_for(side)
            book = books.get(token_id)
            ask = book.best_ask if book is not None else None
            if book is None or ask is None or ask <= 0:
                return OrderResult(None, side, "BLOCKED", "no_ask")
            if book.age_ms() > config.stale_data_max_age_ms:
                return OrderResult(None, side, "BLOCKED", "stale_book")
            floor = TAP_MIN_ASK if min_ask is None else min_ask
            if floor > 0 and ask < floor - 1e-9:  # refused before it counts: no one-second cooldown is started
                return OrderResult(None, side, "BLOCKED", "ask_too_low")
            if max_price_cap is not None and ask > max_price_cap + 1e-9:  # same: nothing is sent above a limit
                return OrderResult(None, side, "BLOCKED", "above_limit")
            # The tap counts from here on, even if the exchange refuses the order: no second try within 1 s.
            self._tap_last_s = now_s
            if request_id:
                self._tap_seen[request_id] = None
                while len(self._tap_seen) > 200:
                    self._tap_seen.popitem(last=False)

            tick = float(getattr(market, "tick_size", 0.01) or 0.01)
            max_price = min(TAP_MAX_PRICE, round(ask + TAP_SLIPPAGE_TICKS * tick, 4))
            if max_price_cap is not None:
                max_price = min(max_price, round(max_price_cap, 4))
            key = f"{mode}:{market.market_id}:{side}:tap:{uuid.uuid4().hex[:10]}:s{TAP_STAGE}"
            # shares of this side are about to change: whatever was known about them is void
            ready_key = (mode, market.market_id, side)
            self._tap_ready.pop(ready_key, None)
            self._tap_gen[ready_key] = self._tap_gen.get(ready_key, 0) + 1
            # The order row is written while the buy is on its way to the exchange, not before it
            # (same as the sells): no database round trip sits between the tap and the order.
            reserve_task = asyncio.ensure_future(
                asyncio.to_thread(self._reserve_tap_order, mode, market, side, token_id, key, notional, ask)
            )
            request = OrderRequest(
                order_key=key,
                client_order_id=f"ord-{uuid.uuid4().hex[:20]}",
                market_id=market.market_id,
                side=side,
                token_id=token_id,
                notional=notional,
                max_price=max_price,
                observed_at_ms=clock.now_ms(),
                asset_version=market.asset_version,
                exclusive=False,  # a tap never waits behind the live order lock (its own guards are above)
            )
            self._logs.log(
                "INFO",
                "order_submit",
                f"TAP marketable BUY {side} {notional:.2f} USDC at ask {ask:.3f}",
                payload={
                    "market_id": market.market_id,
                    "side": side,
                    "best_ask": ask,
                    "notional": notional,
                    "max_price": max_price,
                    "mode": mode,
                    "order_key": key,
                },
                mode=mode,
            )
            try:
                report = await self._executor_provider(mode).place_buy(request)
            except Exception as exc:
                logger.error("executor raised on one-tap buy (%s)", type(exc).__name__)
                report = ExecutionReport(
                    status="SUBMITTED" if mode == "live" else "REJECTED",
                    error=(
                        "order submission outcome is unknown; reconcile before retrying"
                        if mode == "live"
                        else f"{type(exc).__name__}: {exc}"
                    ),
                )
            try:
                order_id = await reserve_task
            except Exception as exc:
                # The row is written in parallel with the exchange call, so a failed write can now be found out
                # after the order left. Never lose the fill: retry once (finding a row that was in fact written).
                logger.error("one-tap order row write failed after the send (%s); retrying once", type(exc).__name__)
                try:
                    order_id = await asyncio.to_thread(
                        self._reserve_tap_order_once, mode, market, side, token_id, key, notional, ask
                    )
                except Exception as exc2:
                    logger.error("one-tap order row retry failed (%s)", type(exc2).__name__)
                    self._logs.log(
                        "ERROR",
                        "error",
                        f"TAP order {report.status} could not be saved: reconcile with the exchange",
                        payload={
                            "order_key": key,
                            "side": side,
                            "exchange_order_id": report.exchange_order_id,
                            "filled_size": report.filled_size,
                            "avg_price": report.avg_price,
                        },
                        mode=mode,
                    )
                    return OrderResult(
                        None,
                        side,
                        report.status,
                        "order_row_missing",
                        report.filled_size,
                        report.avg_price,
                        report.latency_ms,
                        report.exchange_order_id,
                        "the order row could not be saved: check the exchange before retrying",
                    )
            result = await asyncio.to_thread(
                self._finalize_order, order_id, report, self._TapSignal(side), mode
            )
            self._tap_holdings.pop((mode, market.market_id), None)  # reload what is held
            if report.status == "FILLED" and report.fills:
                # fully filled: load the exact holding in the background so a quick "sell" needs no DB read
                self._warm_tap_ready(mode, market.market_id, side)
            if report.fills:
                self._logs.log(
                    "INFO",
                    "fill",
                    f"TAP filled {report.filled_size:.4f} shares @ {report.avg_price or 0:.4f}",
                    payload={
                        "order_id": result.order_id,
                        "filled_size": result.filled_size,
                        "avg_price": result.avg_price,
                        "latency_ms": result.latency_ms,
                        "exchange_order_id": result.exchange_order_id,
                    },
                    mode=mode,
                )
            if report.error or report.status == "REJECTED":
                self._logs.log(
                    "ERROR",
                    "error",
                    f"TAP order {report.status}: {report.error or 'rejected'}",
                    payload={
                        "order_id": result.order_id,
                        "side": side,
                        "signal_ask": ask,
                        "latency_ms": report.latency_ms,
                        "exchange_response": report.raw,
                        "max_price": max_price,
                    },
                    mode=mode,
                )
            return result

    def _warm_tap_ready(self, mode: str, market_id: str, side: str) -> None:
        """Background: read the one-tap holding of `side` once, right after a full fill, for the next manual sell."""
        ready_key = (mode, market_id, side)
        gen = self._tap_gen.get(ready_key, 0)

        async def _run() -> None:
            try:
                holding = await asyncio.to_thread(self.load_stage0_holding, mode, market_id, TAP_STAGE, side)
            except Exception as exc:  # best effort: the sell falls back to reading the database
                logger.debug("tap holding warm-up failed (%s)", type(exc).__name__)
                return
            # a newer tap buy / sell started meanwhile: what was just read may already be out of date
            if holding is not None and not holding.sell_in_flight and self._tap_gen.get(ready_key, 0) == gen:
                self._tap_ready[ready_key] = holding

        task = asyncio.ensure_future(_run())
        self._background_tasks.add(task)
        task.add_done_callback(self._background_tasks.discard)

    async def manual_sell(
        self, market: MarketInfo, books: dict[str, OrderBook], mode: str, config, side: str, stage: int
    ) -> OrderResult:
        """Operator "sell now": sell everything `stage` still holds on `side` at the market, right away.

        No confirmation, no retry gap and no take-profit / stop-loss condition: it only needs shares
        to sell and a bid. Not blocked by a risk halt, since selling only reduces exposure.
        """
        if stage not in SELLABLE_STAGES:
            return OrderResult(None, side, "BLOCKED", "unknown_stage")
        if market.remaining_seconds() <= 0:
            return OrderResult(None, side, "BLOCKED", "market_ended")
        results = await self._handle_stage_exit(market, books, mode, config, stage, manual_side=side)
        return results[0] if results else OrderResult(None, side, "BLOCKED", "no_holding")

    async def limit_sell(
        self,
        market: MarketInfo,
        books: dict[str, OrderBook],
        mode: str,
        config,
        side: str,
        stage: int,
        limit_price: float,
    ) -> OrderResult:
        """The operator's limit sell, fired by the bot once the best bid has reached `limit_price`.

        The limit itself lives in the bot (code), not on the exchange: there is no resting order to cancel
        before the shares can be sold some other way. This only sells what `stage` still holds on `side`, at
        the market, and never below the limit. Like a manual sell it is not held back by a risk halt.
        """
        if stage not in SELLABLE_STAGES:
            return OrderResult(None, side, "BLOCKED", "unknown_stage")
        if market.remaining_seconds() <= 0:
            return OrderResult(None, side, "BLOCKED", "market_ended")
        results = await self._handle_stage_exit(
            market, books, mode, config, stage, manual_side=side, limit_price=limit_price
        )
        return results[0] if results else OrderResult(None, side, "BLOCKED", "no_holding")

    async def manual_sell_all(
        self, market: MarketInfo, books: dict[str, OrderBook], mode: str, config, scope: str = "stages"
    ) -> list[OrderResult]:
        """Operator "sell all": sell what the stages still hold in this market, right now.

        `scope="stages"` (default) is the strategy's stages 0-3 only: one-tap shares are never touched by it.
        `scope="tap"` is the one-tap shares only.

        Each holding that really holds shares gets its own manual sell, run side by side exactly like the
        per-stage exits (separate locks), so one slow stage never delays another. Stages with nothing
        held are skipped. Returns one result per stage that held shares (empty = nothing to sell).
        """
        if market.remaining_seconds() <= 0:
            return [OrderResult(None, "", "BLOCKED", "market_ended")]
        if scope == "tap":
            stages = tuple(stage for stage in SELLABLE_STAGES if stage == TAP_STAGE)
        else:
            stages = tuple(stage for stage in SELLABLE_STAGES if stage != TAP_STAGE)
        # the strategy stages hold one side each; the one-tap stage can hold UP and DOWN at the same time
        lookups = [
            (stage, side)
            for stage in stages
            for side in (("UP", "DOWN") if stage == TAP_STAGE else (None,))
        ]
        held = await asyncio.gather(
            *(
                asyncio.to_thread(self.load_stage0_holding, mode, market.market_id, stage, side)
                for stage, side in lookups
            )
        )
        targets = [(stage, holding.side) for (stage, _), holding in zip(lookups, held) if holding is not None]
        if not targets:
            return []
        return list(
            await asyncio.gather(
                *(
                    self.manual_sell(market, books, mode, config, side, stage)
                    for stage, side in targets
                )
            )
        )

    async def auto_buy(
        self, market: MarketInfo, books: dict[str, OrderBook], mode: str, config, side: str,
        notional: float, max_price: float, min_price: float = 0.0,
    ) -> OrderResult:
        """One Auto Trade market BUY, never above `max_price`. The caller owns the one-position slot."""
        if market.remaining_seconds() <= 0:
            return OrderResult(None, side, "BLOCKED", "market_ended")
        if self._auto_lock.locked():
            return OrderResult(None, side, "BLOCKED", "auto_in_flight")
        async with self._auto_lock:
            if not self._manual_submission_allowed(mode):
                return OrderResult(None, side, "BLOCKED", "bot_not_accepting_orders")
            token_id = market.token_for(side)
            book = books.get(token_id)
            ask = book.best_ask if book is not None else None
            if ask is None or ask <= 0 or ask > max_price + 1e-9 or ask < min_price - 1e-9:
                return OrderResult(None, side, "BLOCKED", "ask_out_of_range")
            if book.age_ms() > config.stale_data_max_age_ms:
                return OrderResult(None, side, "BLOCKED", "stale_book")
            tick = float(getattr(market, "tick_size", 0.01) or 0.01)
            limit = min(round(max_price, 4), round(ask + TAP_SLIPPAGE_TICKS * tick, 4))
            key = f"{mode}:{market.market_id}:{side}:auto:{uuid.uuid4().hex[:10]}:s{AUTO_STAGE}"
            # the row is written before the send: an unknown outcome is then always on record
            order_id = await asyncio.to_thread(
                self._reserve_tap_order, mode, market, side, token_id, key, notional, ask, "auto trade buy"
            )
            request = OrderRequest(
                order_key=key, client_order_id=f"ord-{uuid.uuid4().hex[:20]}", market_id=market.market_id,
                side=side, token_id=token_id, notional=notional, max_price=limit,
                observed_at_ms=clock.now_ms(), asset_version=market.asset_version, exclusive=False,
            )
            try:
                report = await self._executor_provider(mode).place_buy(request)
            except Exception as exc:
                logger.error("executor raised on auto trade buy (%s)", type(exc).__name__)
                report = ExecutionReport(
                    status="SUBMITTED" if mode == "live" else "REJECTED",
                    error="order submission failed; reconcile before retrying",
                )
            result = await asyncio.to_thread(
                self._finalize_order, order_id, report, self._TapSignal(side, "auto trade buy"), mode
            )
            self._auto_holdings.pop((mode, market.market_id), None)
            self._logs.log(
                "INFO", "order_submit", f"AUTO BUY {side} {notional:.2f} USDC at ask {ask:.3f}: {report.status}",
                payload={"market_id": market.market_id, "order_key": key, "max_price": limit},
                mode=mode,
            )
            return result

    async def auto_sell(
        self, market: MarketInfo, books: dict[str, OrderBook], mode: str, config, side: str,
        floor: float | None = None,
    ) -> list[OrderResult]:
        """Sell the Auto Trade shares through the shared exit path: only at `floor` or better when
        given (take profit), else at the market (stop loss, Sell button)."""
        return await self._handle_stage_exit(
            market, books, mode, config, AUTO_STAGE, manual_side=side, limit_price=floor
        )

    async def _handle_stage_exit(
        self,
        market: MarketInfo,
        books: dict[str, OrderBook],
        mode: str,
        config,
        stage: int,
        manual_side: str | None = None,
        limit_price: float | None = None,
    ) -> list[OrderResult]:
        """Sell the shares `stage` bought in this market: at its take-profit price once the best bid
        reaches it, or at the market once the best bid falls to its stop-loss level.
        With `manual_side` set it is the operator's "sell now": sold at the market, no condition.
        With `limit_price` as well it is the operator's limit sell (watched by the bot, never an exchange
        order): due only while the best bid is at or above the limit, and never sold below it."""
        manual = manual_side is not None
        label = "TAP" if stage == TAP_STAGE else "AUTO" if stage == AUTO_STAGE else f"S{stage}"
        # one-tap shares of UP and DOWN sit in the same stage: a manual sell reads the side it is selling
        tap_side = manual_side if stage in (TAP_STAGE, AUTO_STAGE) else None
        reg_key = (mode, market.market_id)
        holdings = self._holdings(stage)
        async with self._exit_locks[stage]:
            if not manual and not self._submission_allowed(mode):
                return []
            ready = None
            if manual and stage == TAP_STAGE:
                # known exactly (fully filled tap buy, read right after it) and used once; every tap buy / sell
                # of this side voids it, anything else is read from the database as before
                ready_key = (mode, market.market_id, manual_side)
                ready = self._tap_ready.pop(ready_key, None)
                self._tap_gen[ready_key] = self._tap_gen.get(ready_key, 0) + 1
            if ready is not None:
                holdings[reg_key] = ready
            elif manual or reg_key not in holdings:
                # a manual sell always reads what is really held, never a cached value
                holdings[reg_key] = await asyncio.to_thread(
                    self.load_stage0_holding, mode, market.market_id, stage, tap_side
                )
            holding = holdings[reg_key]
            if manual and (holding is None or holding.side != manual_side):
                return [OrderResult(None, manual_side, "BLOCKED", "no_holding")]
            if holding is None:
                return []
            if not manual and not config.stage_enabled(stage):
                return []  # switched-off stage: no take-profit, no stop-loss (only a manual sell still works)
            if holding.sell_in_flight:
                return [OrderResult(None, holding.side, "BLOCKED", "sell_in_flight")] if manual else []
            sell_size = _floor_shares(holding.size)
            if sell_size < SELL_DUST:
                holdings[reg_key] = None
                return [OrderResult(None, holding.side, "BLOCKED", "no_holding")] if manual else []
            book = books.get(holding.token_id)
            bid = book.best_bid if book is not None else None
            if manual:
                if bid is None:
                    return [OrderResult(None, holding.side, "BLOCKED", "no_bid")]
                stop_price = None
                if limit_price is not None:
                    # the operator's limit: sold at the market, but only once the bid has reached it and never
                    # below it (no floor tolerance here: "60c or better" must not sell at 59c)
                    if bid + 1e-9 < limit_price:
                        return [OrderResult(None, holding.side, "BLOCKED", "below_limit")]
                    kind = "limit"
                    floor = max(round(limit_price, 6), STOP_LOSS_FLOOR)
                else:
                    kind, floor = "manual", STOP_LOSS_FLOOR  # market sell: no price floor
                sell_key = None
                attempts = 0
                now_ms = clock.now_ms()
            else:
                if stage == 0:
                    sell_price = config.stage0_sell_price_for(holding.cost)
                elif stage == 1:
                    sell_price = config.stage1_sell_price_for(holding.cost)
                elif stage == 2:
                    sell_price = config.stage2_sell_price_for(holding.cost)
                else:
                    sell_price = None  # stage 3 has no take-profit: held to settlement unless its stop-loss fires
                remaining_s = market.remaining_seconds()
                stop_price = config.stop_loss_price_for(stage, holding.cost, remaining_s)
                if bid is None:
                    return []
                if stop_price is not None and bid <= stop_price + 1e-9:
                    kind, floor = "stop_loss", STOP_LOSS_FLOOR
                elif sell_price is not None and bid + 1e-9 >= sell_price:
                    kind = "take_profit"
                    floor = max(
                        round(sell_price - config.sell_floor_tolerance_ticks * SELL_TICK, 6),
                        STOP_LOSS_FLOOR,
                    )
                else:
                    return []  # neither exit is due (or both are switched off): held to settlement
                sell_key = (mode, market.market_id, stage, kind)
                attempts = self._sell_attempts.get(sell_key, 0)
                retry_gap_ms = self._exit_retry_gap_ms
                if attempts >= self.max_sell_attempts:
                    if kind != "stop_loss":
                        return [OrderResult(None, holding.side, "BLOCKED", "max_sell_attempts")]
                    retry_gap_ms = max(retry_gap_ms, STOP_LOSS_SLOW_GAP_MS)
                now_ms = clock.now_ms()
                if now_ms - self._last_sell_ms.get(sell_key, 0) < retry_gap_ms:
                    return []
                self._sell_attempts[sell_key] = attempts + 1
                self._last_sell_ms[sell_key] = now_ms

            def _bids_snapshot() -> dict:
                return {
                    "bids": [[p, sz] for p, sz in book.bid_levels()[:3]] if book is not None else None,
                    "age_ms": round(book.age_ms()) if book is not None and book.updated_at_ms else None,
                }

            book_before = _bids_snapshot()  # the book the exit decision was taken on
            key = f"{mode}:{market.market_id}:{holding.side}:s{stage}{_SELL_MARK}{uuid.uuid4().hex[:8]}"
            # The order row is written while the sell is on its way to the exchange, not before it:
            # no database round trip sits between the exit decision and the order.
            reserve_task = asyncio.ensure_future(
                asyncio.to_thread(self._reserve_sell_order, mode, market, holding, key, sell_size, bid, kind)
            )
            stop_note = (
                f" (stop-loss: bid <= {stop_price:.3f}, {config.stop_loss_pct_for(stage, holding.cost, remaining_s):g}% under cost)"
                if kind == "stop_loss"
                else ""
            )
            self._logs.log(
                "WARNING" if kind == "stop_loss" else "INFO",
                "order_submit",
                f"{label} {'STOP-LOSS ' if kind == 'stop_loss' else 'MANUAL ' if kind == 'manual' else 'LIMIT ' if kind == 'limit' else ''}marketable SELL "
                f"{holding.side} {sell_size:.2f} shares at bid {bid:.3f}{stop_note}",
                payload={
                    "market_id": market.market_id,
                    "side": holding.side,
                    "size": sell_size,
                    "best_bid": bid,
                    "min_price": floor,
                    "exit_kind": kind,
                    "stop_price": stop_price,
                    "buy_cost": holding.cost,
                    "mode": mode,
                    "order_key": key,
                    "attempt": attempts + 1,
                },
                mode=mode,
            )
            request = SellRequest(
                order_key=key,
                client_order_id=f"ord-{uuid.uuid4().hex[:20]}",
                market_id=market.market_id,
                side=holding.side,
                token_id=holding.token_id,
                size=sell_size,
                min_price=floor,
                observed_at_ms=now_ms,
                    asset_version=market.asset_version,
            )
            sent_ms = clock.now_ms()
            book_at_send = _bids_snapshot()  # the book right before the order leaves
            try:
                report = await self._executor_provider(mode).place_sell(request)
            except Exception as exc:
                logger.error("executor raised on sell (%s)", type(exc).__name__)
                report = ExecutionReport(
                    status="SUBMITTED" if mode == "live" else "REJECTED",
                    error=(
                        "sell submission outcome is unknown; reconcile before retrying"
                        if mode == "live"
                        else f"{type(exc).__name__}: {exc}"
                    ),
                )
            order_id = await reserve_task
            result = await asyncio.to_thread(
                self._finalize_sell_order,
                order_id,
                report,
                holding.side,
                mode,
                stage,
                f"stage{stage}_stop_loss"
                if kind == "stop_loss"
                else f"stage{stage}_limit"
                if kind == "limit"
                else f"stage{stage}_manual"
                if manual
                else None,
            )
            holdings[reg_key] = await asyncio.to_thread(
                self.load_stage0_holding, mode, market.market_id, stage, tap_side
            )
            if sell_key is not None and isinstance(report.raw, dict) and report.raw.get("http_status") == 429:
                # Rate limited by the CLOB (Retry-After): do not hammer it, wait ~250 ms for this exit.
                self._last_sell_ms[sell_key] = clock.now_ms() + 200
                # the rate limit refused the order before it reached the book: not the exit's fault,
                # so the try does not use up its fast-attempt budget
                self._sell_attempts[sell_key] = attempts
            if report.fills:
                if sell_key is not None:
                    self._sell_attempts.pop(sell_key, None)
                self._logs.log(
                    "INFO",
                    "fill",
                    f"{label} sold {report.filled_size:.4f} shares @ {report.avg_price or 0:.4f}",
                    payload={
                        "order_id": result.order_id,
                        "filled_size": result.filled_size,
                        "avg_price": result.avg_price,
                        "latency_ms": result.latency_ms,
                        "exchange_order_id": result.exchange_order_id,
                        # why a sell filled far from the bid it was decided on: waiting before the
                        # order left (decision_to_send_ms) vs a thin book (compare the bid levels)
                        "exit_kind": kind,
                        "decision_bid": bid,
                        "decision_to_send_ms": sent_ms - now_ms,
                        "book_at_decision": book_before,
                        "book_at_send": book_at_send,
                    },
                    mode=mode,
                )
            if report.error or report.status == "REJECTED":
                self._logs.log(
                    "WARNING" if report.fills or report.status == "CANCELED" else "ERROR",
                    "error",
                    f"{label} sell {report.status}: {report.error or 'rejected'}",
                    payload={
                        "order_id": result.order_id,
                        "side": holding.side,
                        "best_bid": bid,
                        "exchange_response": report.raw,
                        "book_at_submit": book_before,
                        "attempt": attempts + 1,
                    },
                    mode=mode,
                )
            return [result]

    @staticmethod
    def _reserve_sell_order(
        mode: str,
        market: MarketInfo,
        holding: Stage0Holding,
        key: str,
        size: float,
        bid: float,
        kind: str = "take_profit",
    ) -> int:
        with session_scope() as session:
            order = Order(
                order_key=key,
                client_order_id=f"ord-{uuid.uuid4().hex[:20]}",
                mode=mode,
                market_id=market.market_id,
                side=holding.side,
                token_id=holding.token_id,
                status="PENDING",
                requested_notional=round(size * bid, 6),
                requested_price=bid,
                reason=f"stage{holding.stage}_{kind}",
            )
            session.add(order)
            session.flush()
            return order.id

    def _finalize_sell_order(
        self,
        order_id: int,
        report: ExecutionReport,
        side: str,
        mode: str,
        stage: int = 0,
        reason: str | None = None,
    ) -> OrderResult:
        with session_scope() as session:
            order = session.get(Order, order_id)
            if order is None:
                return OrderResult(None, side, "REJECTED", "missing_order")
            order.status = report.status
            order.filled_size = round(order.filled_size + report.filled_size, 10)
            if report.filled_size > 0 and report.avg_price:
                order.avg_fill_price = report.avg_price
            order.fee = round(order.fee + report.fee, 10)
            order.submitted_price = report.submitted_price or order.submitted_price
            order.exchange_order_id = report.exchange_order_id or order.exchange_order_id
            order.latency_ms = report.latency_ms
            order.route = report.route or order.route
            order.error = report.error
            self._portfolio.apply_sell_report(
                session, mode, order, report,
                basis=self.stage0_basis(session, mode, order.market_id, order.side, stage),
            )
            result = OrderResult(
                order.id,
                side,
                order.status,
                reason or f"stage{stage}_sell",
                order.filled_size,
                order.avg_fill_price,
                order.latency_ms,
                order.exchange_order_id,
                order.error,
            )
            session.flush()
        return result


__all__ = ["OrderManager", "OrderResult", "datetime", "timezone", "Position"]

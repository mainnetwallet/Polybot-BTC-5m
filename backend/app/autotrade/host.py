"""Auto Trade host adapter: the Port the service trades through, built on the running bot.

It owns no strategy. It reads what Auto Trade holds from the database (tag "auto", stage 8 orders), sends
orders through the order manager's auto_buy / auto_sell, judges the shared safety gates and builds the
BTC inputs. `bot` is used by duck typing (see tests/test_autotrade_host.py for the fake).
"""

from __future__ import annotations

import asyncio
import logging
import time

from sqlalchemy import select

from app.autotrade.config import AutoTradeConfig
from app.autotrade.engine import min_ask_for
from app.autotrade.guards import BtcView, btc_view
from app.autotrade.service import Gates, Holding
from app.autotrade.state import SIDES
from app.database.models import Order, Position
from app.database.session import session_scope
from app.services import telegram_format as tg
from app.order_manager.manager import ACTIVE_STATUSES, SELL_DUST, SELL_TICK, OrderManager
from app.portfolio.service import AUTO_STAGE

logger = logging.getLogger(__name__)

CACHE_TTL_S = 2.0  # live outcomes can change behind our back (reconcile loop): re-read this often
BUY_RETRY_GAP_S = 1.0  # after a buy that did not go through: no hammering the exchange
SELL_RETRY_GAP_S = 0.25  # after a sell that did not fill (rate limit, thin book)
SELL_SLOW_GAP_S = 1.0  # ... and after SELL_FAST_ATTEMPTS failures in a row
SELL_FAST_ATTEMPTS = 5


class BotPort:
    def __init__(self, bot) -> None:
        self._bot = bot
        self._cache: dict[tuple[str, str], tuple[float, Holding | None]] = {}
        self._dirty: set[tuple[str, str]] = set()
        # Today's Auto Trade results (see Portfolio.record_auto_result): losses never netted against wins
        self._ledger: dict | None = None
        self._alerted_floor: str | None = None  # the daily window the "stopped for today" alert went out for
        self._pnl_at = 0.0
        # bumped whenever the limit state must be judged again (a sale was booked, a reset, a new start): a read that
        # was already running then must not stamp its older numbers as fresh
        self._pnl_gen = 0
        self._global_halt: str | None = None
        self._btc: tuple[int, BtcView] | None = None
        self._next_buy_at = 0.0
        self._next_sell_at = 0.0
        self._sell_failures = 0
        self.last_error: str | None = None

    # ---------------------------------------------------------------- holding
    def _key(self, market_id: str) -> tuple[str, str]:
        return (self._bot._mode, market_id)

    def reset_daily_state(self) -> None:
        """A manual daily reset happened: forget the cached limit state so the next check starts from zero."""
        self._ledger = None
        self._global_halt = None
        self._alerted_floor = None
        self._stale_pnl()

    def _stale_pnl(self) -> None:
        """The daily limits must be read again before the next buy, also if a read is running right now."""
        self._pnl_at = 0.0
        self._pnl_gen += 1

    def invalidate(self, market_id: str | None = None) -> None:
        self._stale_pnl()
        for key in list(self._cache):
            if market_id is None or key[1] == market_id:
                self._dirty.add(key)

    def known_empty(self, market_id: str) -> bool:
        """True once a read said Auto Trade holds nothing here (keeps the stopped hot path free)."""
        entry = self._cache.get(self._key(market_id))
        return entry is not None and entry[1] is None and self._key(market_id) not in self._dirty

    async def refresh(self, market_id: str, force: bool = False) -> None:
        """Re-read the holding when it is unknown, dirty or older than the TTL (database read in a thread)."""
        key = self._key(market_id)
        entry = self._cache.get(key)
        fresh = entry is not None and key not in self._dirty and time.monotonic() - entry[0] < CACHE_TTL_S
        if fresh and not force:
            return
        mode = key[0]
        holding = await asyncio.to_thread(self._read_holding, mode, market_id)
        self._cache[key] = (time.monotonic(), holding)
        self._dirty.discard(key)
        if len(self._cache) > 20:
            for stale in sorted(self._cache, key=lambda k: self._cache[k][0])[:-10]:
                self._cache.pop(stale, None)

    @staticmethod
    def _read_holding(mode: str, market_id: str) -> Holding | None:
        with session_scope() as session:
            orders = session.execute(
                select(Order).where(Order.mode == mode, Order.market_id == market_id)
            ).scalars().all()
            orders = [o for o in orders if OrderManager._key_stage(o.order_key) == AUTO_STAGE]
            if not orders:
                return None
            positions = {
                (p.side, p.tag or ""): p
                for p in session.execute(
                    select(Position).where(Position.mode == mode, Position.market_id == market_id)
                ).scalars().all()
            }
            active = [o for o in orders if o.status in ACTIVE_STATUSES]
            for side in SIDES:
                held = OrderManager.stage0_holding_in_session(
                    session, mode, market_id, AUTO_STAGE, side, orders=orders, positions=positions
                )
                if held is not None and held.size >= SELL_DUST:
                    pending = held.sell_in_flight or any(o.side == side for o in active)
                    return Holding(side, held.size, held.cost or 0.0, pending)
            if active:  # a buy is on its way (or its outcome is unknown): the slot is taken
                return Holding(active[0].side, 0.0, 0.0, True)
            return None

    def position(self, market_id: str) -> Holding | None:
        entry = self._cache.get(self._key(market_id))
        return entry[1] if entry else None

    # ------------------------------------------------------------------ gates
    def gates(self) -> Gates:
        bot = self._bot
        cfg = bot.autotrade_settings.get()
        market = bot._market
        limit = float(bot.runtime.get().stale_data_max_age_ms)
        stale = market is None
        if market is not None:
            for token in (market.up_token_id, market.down_token_id):
                book = bot.data.books.get(token)
                if book is None or book.age_ms() > limit:
                    stale = True
        daily = self.limit_reached(cfg) is not None
        return Gates(kill_switch=bot._kill_switch, buy_guard_off=bot._buys_off, daily_limit=daily, stale=stale)

    def limit_reached(self, cfg: AutoTradeConfig) -> str | None:
        """Which daily loss / profit limit is hit (as of the last refresh_pnl), or None."""
        ledger = self._ledger
        if cfg.max_daily_loss > 0 and ledger is not None and ledger["loss"] <= -cfg.max_daily_loss + 1e-9:
            return "daily loss limit"
        # profit target looks at the net result of today's Auto Trade sales and settlements
        if cfg.daily_profit_target > 0 and ledger is not None:
            if ledger["win"] + ledger["loss"] >= cfg.daily_profit_target - 1e-9:
                return "daily profit target"
        if self._global_halt is not None:
            return self._global_halt
        if self._bot._risk_halt_reason is not None:
            return str(self._bot._risk_halt_reason)
        return None

    async def refresh_pnl(self) -> None:
        """Re-judge the daily loss / profit limits, at most every 2 s: Auto Trade's own and the global ones."""
        if time.monotonic() - self._pnl_at < 2.0:
            return
        bot = self._bot
        main = bot.runtime.get()
        cfg = bot.autotrade_settings.get()
        for _attempt in range(3):
            gen = self._pnl_gen
            ledger = await asyncio.to_thread(self._read_ledger, bot._mode, bot.portfolio)
            halted = None
            if main.max_daily_loss > 0 or main.daily_profit_target > 0:
                halted = await asyncio.to_thread(
                    self._read_global_halt, bot._mode, bot.portfolio, bot._marks(),
                    bot.settings.daily_limit_include_unrealized, main.max_daily_loss, main.daily_profit_target,
                )
            self._ledger = ledger
            self._global_halt = halted
            if cfg.max_daily_loss > 0:
                self._alert_daily_stop(cfg.max_daily_loss, ledger)
            if gen == self._pnl_gen:
                self._pnl_at = time.monotonic()
                return
            # a sale was booked (or a reset happened) while this read ran: it may not include it. Read again,
            # never let these numbers pass as fresh: a buy right after a losing sale must see that loss.

    @staticmethod
    def _read_global_halt(
        mode: str, portfolio, marks: dict, include_unrealized: bool, max_loss: float, target: float
    ) -> str | None:
        """The strategy's daily limits. Loss: the losing stage trades added up. Profit: the net stage result."""
        with session_scope() as session:
            unrealized = portfolio.unrealized_pnl(session, mode, marks, include_tap=False)
            loss = portfolio.stage_loss_for_limit(session, mode, unrealized, include_unrealized)
            summary = portfolio.pnl_summary(session, mode, unrealized, include_tap=False)
        if max_loss > 0 and loss <= -max_loss + 1e-9:  # wins never pay a loss back
            return "global daily loss limit"
        pnl = summary["daily_pnl"] if include_unrealized else summary["realized_pnl"]
        if target > 0 and pnl >= target - 1e-9:
            return "global daily profit target"
        return None

    @staticmethod
    def _read_ledger(mode: str, portfolio) -> dict:
        """Today's Auto Trade results, trade by trade: {loss (<= 0), win, losses, wins, floor}."""
        with session_scope() as session:
            return portfolio.auto_ledger(session, mode)

    def _alert_daily_stop(self, limit: float, ledger: dict) -> None:
        """Telegram, once per daily window: the losing trades alone reached the limit, so no more buys today."""
        if ledger["loss"] > -limit + 1e-9 or self._alerted_floor == ledger["floor"]:
            return
        self._alerted_floor = ledger["floor"]
        bot = self._bot
        bot.logs.log(
            "CRITICAL", "risk",
            f"auto trade: daily stop loss reached, losses {ledger['loss']:.2f} (limit {limit:.2f}). No more buys today.",
            mode=bot._mode,
        )
        bot._notify_telegram(
            tg.auto_daily_stop(
                loss=ledger["loss"], limit=limit, losses=ledger["losses"], win=ledger["win"], wins=ledger["wins"]
            )
        )
        bot._schedule_broadcast()

    # -------------------------------------------------------------------- btc
    def btc(self, cfg: AutoTradeConfig) -> BtcView:
        """BTC inputs of the live market (cached per second: the volatility maths walks the tick list)."""
        bot = self._bot
        market = bot._market
        now_ms = int(time.time() * 1000)
        if self._btc is not None and self._btc[0] == now_ms // 1000:
            return self._btc[1]
        view = BtcView()
        try:
            price, beat, _issue = bot.btc.gap_inputs(market)
            horizon_ms = int((cfg.vol_long_seconds + 30) * 1000)
            ticks = bot.btc.recent_ticks(now_ms - horizon_ms)
            view = btc_view(ticks, now_ms, price, beat, cfg)
        except Exception:  # a BTC problem must never stop the trading loop: no data blocks the buy instead
            logger.exception("auto trade BTC inputs failed")
        self._btc = (now_ms // 1000, view)
        return view

    # ----------------------------------------------------------------- orders
    async def buy(self, market_id: str, side: str, notional: float, max_price: float) -> None:
        bot = self._bot
        market = bot._market
        now = time.monotonic()
        if market is None or market.market_id != market_id or now < self._next_buy_at:
            return
        try:
            balance = await bot._balance_fast()
            if notional > balance + 1e-9:
                self._buy_failed(f"not enough balance: ${balance:.2f} available")
                return
            # last look right before the order leaves: the decision used a BTC view up to a second old, and the
            # balance read above took time. The gap must still favour the side being bought.
            blocked = self.gap_blocker(market, side, bot.autotrade_settings.get())
            if blocked:
                self._buy_failed(f"buy blocked: {blocked}")
                return
            result = await bot.orders.auto_buy(
                market, bot.data.books, bot._mode, bot.runtime.get(), side, notional, max_price,
                min_price=min_ask_for(bot.autotrade.cycles, bot.autotrade_settings.get(), market.remaining_seconds()),
            )
        except Exception as exc:  # never let an order problem escape into the book-event path
            logger.exception("auto trade buy failed")
            self._buy_failed(f"{type(exc).__name__}")
            await self.refresh(market_id, force=True)  # an unknown outcome still occupies the slot
            return
        await self.refresh(market_id, force=True)
        if result.status in {"BLOCKED", "REJECTED", "CANCELED"} and result.filled_size <= 0:
            self._buy_failed(f"buy {result.status.lower()}: {result.error or result.reason}")
        else:
            self.last_error = None
            bot._schedule_broadcast()

    def gap_blocker(self, market, side: str, cfg: AutoTradeConfig) -> str | None:
        """Why the BTC gap forbids a buy of `side` right now (a fresh read, no cache), or None when it allows it.

        UP needs BTC at least min_gap_usd ABOVE the price to beat, DOWN at least min_gap_usd BELOW it. A gap on the
        other side, a gap that shrank under the minimum, or no BTC data at all all block. min_gap_usd 0 = rule off.
        """
        if cfg.min_gap_usd <= 0:
            return None
        try:
            price, beat, issue = self._bot.btc.gap_inputs(market)
        except Exception:  # a BTC problem must never stop the trading loop: no data blocks the buy instead
            logger.exception("auto trade gap re-check failed")
            return "BTC gap unavailable at buy time"
        if price is None or beat is None:
            return f"BTC gap unavailable at buy time ({issue or 'no data'})"
        favourable = price - beat if side == "UP" else beat - price
        if favourable < cfg.min_gap_usd:
            where = "against" if favourable < 0 else "too small for"
            return (
                f"BTC gap {price - beat:+.2f} is {where} a {side} buy at buy time "
                f"(needs {cfg.min_gap_usd:g} on the {'above' if side == 'UP' else 'below'} side)"
            )
        return None

    def _buy_failed(self, message: str) -> None:
        self.last_error = message
        self._next_buy_at = time.monotonic() + BUY_RETRY_GAP_S
        self._bot.logs.log("WARNING", "system", f"auto trade: {message}", mode=self._bot._mode)

    async def sell(self, market_id: str, side: str, reason: str) -> None:
        bot = self._bot
        market = bot._market
        now = time.monotonic()
        if market is None or market.market_id != market_id or now < self._next_sell_at:
            return
        cfg = bot.autotrade_settings.get()
        main = bot.runtime.get()
        floor = None
        if reason == "TAKE_PROFIT":
            floor = round(cfg.sell_price_at(bot.autotrade.sell_phase_seconds(market.remaining_seconds())) - main.sell_floor_tolerance_ticks * SELL_TICK, 6)
        results = await self._sell(bot, market, main, side, floor)
        await self.refresh(market_id, force=True)
        sold = any(r.filled_size > 0 for r in results)
        if sold:
            self._sell_failures = 0
            self._stale_pnl()  # judge the daily loss again before any new buy
            self._next_sell_at = 0.0
            self.last_error = None
            bot._schedule_broadcast()
            return
        self._sell_failures += 1
        gap = SELL_RETRY_GAP_S if self._sell_failures <= SELL_FAST_ATTEMPTS else SELL_SLOW_GAP_S
        self._next_sell_at = time.monotonic() + gap
        if results:
            self.last_error = f"sell {results[0].status.lower()}: {results[0].error or results[0].reason}"

    @staticmethod
    async def _sell(bot, market, main, side: str, floor: float | None) -> list:
        try:
            return await bot.orders.auto_sell(market, bot.data.books, bot._mode, main, side, floor=floor)
        except Exception:
            logger.exception("auto trade sell failed")
            return []

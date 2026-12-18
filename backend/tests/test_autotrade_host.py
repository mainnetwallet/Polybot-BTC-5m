"""Auto Trade on the real bot (paper engine): independence from the main bot's Start / Stop, buy, sell, stop with a position."""

from __future__ import annotations

import time
from types import SimpleNamespace

import pytest

from sqlalchemy import select

from app.config.runtime import SettingsService
from app.config.settings import get_settings
from app.database.models import Order, Position
from app.database.session import session_scope
from app.monitoring.logs import NullPublisher
from app.portfolio.analytics import AnalyticsService
from app.portfolio.service import AUTO_STAGE, AUTO_TAG, Portfolio
from app.risk_manager import buy_guard
from app.services.bot import BotError, TradingBot

from .helpers import books_for, make_market

# every guard layer that needs history or BTC data is off: these tests are about wiring, not about the guards
FLAT = dict(
    min_z=0, vol_spike_ratio=0, min_history_seconds=0, calm_seconds=0, max_spread=0, feature_log_file="",
    crash_guard_enabled=False, jump_guard_enabled=False, flip_guard_enabled=False, chop_guard_enabled=False,
)


def _bot(market, main_status="STOPPED"):
    settings = get_settings()
    portfolio = Portfolio(settings)
    bot = TradingBot(settings, SettingsService(settings), portfolio, AnalyticsService(), NullPublisher())
    with session_scope() as session:
        portfolio.ensure_accounts(session)
        account = portfolio.account(session, "paper")
        account.balance = account.starting_balance = 10.0
    bot.autotrade_settings._defaults.update(FLAT)
    bot._market = market
    bot._status = main_status
    bot.data.set_market(market)
    bot.btc.gap_inputs = lambda _market: (100_100.0, 100_000.0, "")
    return bot


def _quote(bot, market, up_ask, up_bid, down_ask=0.08, down_bid=0.07):
    books = books_for(market, up_ask=up_ask, down_ask=down_ask)
    books[market.up_token_id].bids = {up_bid: 1000.0}
    books[market.down_token_id].bids = {down_bid: 1000.0}
    bot.data._books = dict(books)
    now = time.time()
    for side, ask, bid in (("UP", up_ask, up_bid), ("DOWN", down_ask, down_bid)):
        bot.autotrade.observe(market.market_id, now, {side: (ask, bid)})


async def _step(bot, market):
    """One Auto Trade pass. start_autotrade() also wakes the background worker: wait for it, so a pass that the
    service drops because the worker is mid-order (by design) can not make the assertions race."""
    await bot._autotrade_step(market)
    task = bot._at_task
    if task is not None:
        await task


def _orders():
    with session_scope() as session:
        return session.execute(select(Order).order_by(Order.id)).scalars().all()


async def test_fresh_bot_is_stopped_and_never_buys():
    market = make_market(remaining=90)
    bot = _bot(market)
    assert bot.autotrade.running is False
    _quote(bot, market, 0.91, 0.90)
    await _step(bot, market)
    assert _orders() == []
    assert bot.autotrade.last is None or bot.autotrade.last.reason == "AUTOTRADE_STOPPED"


async def test_autotrade_buys_and_sells_while_the_main_bot_is_stopped():
    market = make_market(remaining=90)
    bot = _bot(market, "STOPPED")
    await bot.start_autotrade()
    assert bot.autotrade.running and bot._status == "STOPPED"  # starting Auto Trade never starts the main bot

    _quote(bot, market, 0.91, 0.90)
    await _step(bot, market)
    rows = _orders()
    assert [(o.side, o.status, o.order_key and bot.orders._key_stage(o.order_key)) for o in rows] == [
        ("UP", "FILLED", AUTO_STAGE)
    ]
    with session_scope() as session:
        position = session.execute(select(Position)).scalars().one()
    assert position.tag == AUTO_TAG and position.side == "UP"

    _quote(bot, market, 0.97, 0.90)  # SLOT_BUSY: no second buy
    await _step(bot, market)
    assert len(_orders()) == 1

    _quote(bot, market, 0.99, 0.98)  # bid at the sell price -> take profit
    await _step(bot, market)
    assert [o.status for o in _orders()] == ["FILLED", "FILLED"]
    assert bot._status == "STOPPED"  # and it still did not touch the main bot

    _quote(bot, market, 0.93, 0.92)  # slot free again: re-entry buys
    await _step(bot, market)
    assert len(_orders()) == 3


async def test_main_bot_running_with_autotrade_stopped_never_buys():
    market = make_market(remaining=90)
    bot = _bot(market, "RUNNING")
    _quote(bot, market, 0.91, 0.90)
    await _step(bot, market)
    assert _orders() == []
    assert bot._status == "RUNNING" and bot.autotrade.running is False


async def test_start_and_stop_are_independent_of_each_other():
    market = make_market(remaining=90)
    bot = _bot(market, "RUNNING")
    await bot.start_autotrade()
    assert bot._status == "RUNNING" and bot.autotrade.running
    await bot.stop_autotrade()
    assert bot._status == "RUNNING" and not bot.autotrade.running  # stopping Auto Trade leaves the main bot running
    bot._status = "STOPPED"
    await bot.start_autotrade()
    assert bot.autotrade.running and bot._status == "STOPPED"


async def test_stop_with_an_open_position_still_sells_but_never_buys_again():
    market = make_market(remaining=90)
    bot = _bot(market)
    await bot.start_autotrade()
    _quote(bot, market, 0.91, 0.90)
    await _step(bot, market)
    assert len(_orders()) == 1

    await bot.stop_autotrade()
    _quote(bot, market, 0.99, 0.98)
    await _step(bot, market)
    assert [o.status for o in _orders()] == ["FILLED", "FILLED"]  # the position is sold at the target

    _quote(bot, market, 0.93, 0.92)
    await _step(bot, market)
    assert len(_orders()) == 2  # stopped: no re-entry


async def test_kill_switch_blocks_the_buy():
    market = make_market(remaining=90)
    bot = _bot(market)
    await bot.start_autotrade()
    bot._kill_switch = True
    _quote(bot, market, 0.91, 0.90)
    await _step(bot, market)
    assert _orders() == []
    assert bot.autotrade.last.reason == "KILL_SWITCH"


async def test_stale_book_blocks_the_buy():
    market = make_market(remaining=90)
    bot = _bot(market)
    await bot.start_autotrade()
    _quote(bot, market, 0.91, 0.90)
    for book in bot.data._books.values():
        book.updated_at_ms -= 60_000
    await _step(bot, market)
    assert _orders() == []
    assert bot.autotrade.last.reason == "STALE_BOOK"


async def test_no_order_after_the_market_expired():
    market = make_market(remaining=-1)
    bot = _bot(market)
    await bot.start_autotrade()
    _quote(bot, market, 0.91, 0.90)
    await _step(bot, market)
    assert _orders() == []


async def test_open_position_is_settled_at_expiry_like_any_other():
    market = make_market(remaining=90)
    bot = _bot(market)
    await bot.start_autotrade()
    _quote(bot, market, 0.91, 0.90)
    await _step(bot, market)
    with session_scope() as session:
        closed = bot.portfolio.settle(session, "paper", market.market_id, "UP")
    assert [(p.tag, p.status, p.resolution) for p in closed] == [(AUTO_TAG, "closed", "UP")]
    assert closed[0].realized_pnl > 0


async def test_buy_guard_breaker_trips_while_only_auto_trade_runs():
    market = make_market()
    bot = _bot(market)
    trip = SimpleNamespace(code=buy_guard.GAP_GUARD, message="m", value=600.0, limit=500.0, details=())
    bot._guard_readings = lambda *a: ({buy_guard.GAP_GUARD: trip}, 600.0, None)
    bot._buy_switch_tick()
    assert not bot._buys_off  # both stopped: nothing is judged
    bot.autotrade.start()
    bot._buy_switch_tick()
    assert bot._buys_off


async def test_global_daily_loss_stop_blocks_auto_trade():
    market = make_market()
    bot = _bot(market)
    limit = bot.runtime.get().max_daily_loss or 1.0
    with session_scope() as session:
        bot.runtime.update(session, {"max_daily_loss": limit})
    with session_scope() as session:  # stage trades lost the limit, a stage win on top does not pay it back
        bot.portfolio.record_result(session, "paper", "", -limit)
        bot.portfolio.record_result(session, "paper", "", 5.0)
    assert not bot._autotrade_port.gates().daily_limit
    bot.autotrade.start()
    bot._autotrade_port.invalidate()
    await bot._autotrade_port.refresh_pnl()
    assert bot._autotrade_port.gates().daily_limit


async def test_auto_buy_never_fills_below_the_entry_minimum():
    market = make_market()
    bot = _bot(market)
    _quote(bot, market, up_ask=0.80, up_bid=0.79)
    result = await bot.orders.auto_buy(
        market, bot.data.books, "paper", bot.runtime.get(), "UP", 2.0, 0.94, min_price=0.90
    )
    assert result.status == "BLOCKED"


async def test_paper_reset_is_refused_while_auto_trade_runs():
    bot = _bot(make_market())
    bot.autotrade.start()
    with pytest.raises(BotError):
        await bot.reset_paper_account(10.0)


async def test_main_dashboard_positions_leave_auto_trade_out():
    market = make_market(remaining=90)
    bot = _bot(market)
    await bot.start_autotrade()
    _quote(bot, market, 0.91, 0.90)
    await _step(bot, market)
    assert bot._autotrade_port.position(market.market_id) is not None
    assert [p for p in (await bot.snapshot())["positions"] if p["tag"] == AUTO_TAG] == []


async def test_stop_loss_sells_through_the_real_order_path():
    market = make_market(remaining=90)
    bot = _bot(market)
    await bot.start_autotrade()
    _quote(bot, market, 0.91, 0.90)
    await _step(bot, market)
    _quote(bot, market, 0.76, 0.75)  # more than 15% below the buy price
    await _step(bot, market)
    assert bot._autotrade_port.position(market.market_id) is None
    assert [o.status for o in _orders()] == ["FILLED", "FILLED"]


@pytest.mark.parametrize("exit_bid,buys_again", [(0.75, True), (0.40, False)])
async def test_default_daily_loss_limit_of_1_usdc(exit_bid, buys_again):
    market = make_market(remaining=90)
    bot = _bot(market)
    await bot.start_autotrade()
    _quote(bot, market, 0.91, 0.90)
    await _step(bot, market)
    _quote(bot, market, exit_bid + 0.01, exit_bid)  # stop-loss: about 0.35 or 1.12 USDC lost
    await _step(bot, market)
    bot._autotrade_port._next_buy_at = 0.0
    _quote(bot, market, 0.91, 0.90)
    await _step(bot, market)
    assert len(_orders()) == (3 if buys_again else 2)
    if not buys_again:
        assert not bot.autotrade.running  # limit reached: turned itself off


def _book_results(bot, *results):
    with session_scope() as session:
        for pnl in results:
            bot.portfolio.record_auto_result(session, "paper", pnl)


async def test_daily_stop_loss_counts_losses_only_and_alerts_once():
    """3 wins of +1, then -0.30, a win, then -0.80: net is positive but the losses add up to 1.10 >= 1.00."""
    market = make_market()
    bot = _bot(market)
    sent = []
    bot._notify_telegram = lambda text, keyboard=None: sent.append(text)
    bot.autotrade.start()
    port = bot._autotrade_port
    _book_results(bot, 1.0, 1.0, 1.0, -0.30, 0.50)
    port.invalidate()
    await port.refresh_pnl()
    assert not port.gates().daily_limit  # 0.30 lost so far
    assert sent == []
    _book_results(bot, -0.80)
    port.invalidate()
    await port.refresh_pnl()
    assert port.gates().daily_limit  # 1.10 lost, even though the day is +2.40 net
    assert len(sent) == 1 and "daily stop loss" in sent[0] and "-$1.10" in sent[0] and "+$3.50" in sent[0]
    port.invalidate()
    await port.refresh_pnl()
    assert len(sent) == 1  # one alert per day, not one per check


async def test_daily_stop_loss_wins_never_pay_losses_back():
    market = make_market()
    bot = _bot(market)
    bot.autotrade.start()
    _book_results(bot, -0.60, 5.0, -0.60)
    port = bot._autotrade_port
    port.invalidate()
    await port.refresh_pnl()
    assert port._ledger["loss"] == pytest.approx(-1.2)
    assert port.gates().daily_limit


async def test_daily_reset_starts_a_new_loss_ledger():
    market = make_market()
    bot = _bot(market)
    bot.autotrade.start()
    _book_results(bot, -1.5)
    port = bot._autotrade_port
    port.invalidate()
    await port.refresh_pnl()
    assert port.gates().daily_limit
    with session_scope() as session:
        bot.portfolio.reset_daily(session, "paper")
    port.invalidate()
    await port.refresh_pnl()
    assert not port.gates().daily_limit


@pytest.mark.parametrize("field,pnl", [("max_daily_loss", -1.0), ("daily_profit_target", 2.0)])
async def test_daily_limit_turns_auto_trade_off(field, pnl):
    market = make_market(remaining=90)
    bot = _bot(market)
    bot.autotrade_settings._defaults.update(max_daily_loss=1.0, daily_profit_target=2.0)
    await bot.start_autotrade()
    _book_results(bot, pnl)
    bot._autotrade_port.invalidate()
    _quote(bot, market, 0.91, 0.90)
    await _step(bot, market)
    assert not bot.autotrade.running
    assert _orders() == []


@pytest.mark.parametrize("field,pnl", [("max_daily_loss", -1.0), ("daily_profit_target", 2.0)])
async def test_daily_reset_lets_auto_trade_start_and_buy_again(field, pnl):
    market = make_market(remaining=90)
    bot = _bot(market)
    bot.autotrade_settings._defaults.update(max_daily_loss=1.0, daily_profit_target=2.0)
    await bot.start_autotrade()
    _book_results(bot, pnl)
    bot._autotrade_port.invalidate()
    _quote(bot, market, 0.91, 0.90)
    await _step(bot, market)
    assert not bot.autotrade.running  # the limit turned it off

    await bot.reset_daily_stats()
    assert bot._autotrade_port._ledger is None  # the cached limit state is gone

    await bot.start_autotrade()
    _quote(bot, market, 0.91, 0.90)
    await _step(bot, market)
    assert bot.autotrade.running
    assert len(_orders()) == 1  # it buys again


async def test_broadcast_requests_are_merged(monkeypatch):
    """A burst of _schedule_broadcast() calls builds few snapshots, not one each (a flickering decision used to
    start a database read + fan-out per change), and the last request is never lost."""
    import asyncio

    market = make_market()
    bot = _bot(market)
    built = []

    async def fake_broadcast():
        built.append(1)
        await asyncio.sleep(0.05)  # a snapshot takes a while

    monkeypatch.setattr(bot, "_broadcast_state", fake_broadcast)
    for _ in range(50):
        bot._schedule_broadcast()
        await asyncio.sleep(0)
    await bot._broadcast_task
    assert 1 <= len(built) <= 2  # the first one, plus one pass for everything that came in meanwhile
    count = len(built)
    bot._schedule_broadcast()  # a later request is served again
    await bot._broadcast_task
    assert len(built) == count + 1


async def test_limit_read_that_races_a_booked_sale_is_read_again(monkeypatch):
    """A daily-limit read that started before a sale was booked must not pass as fresh: the next buy has to see
    that loss (it used to stamp its older numbers as fresh and could buy again within the 2 s cache)."""
    import asyncio

    from app.autotrade.host import BotPort

    market = make_market(remaining=90)
    bot = _bot(market)
    port = bot._autotrade_port
    calls = []

    def fake_read(mode, portfolio):
        calls.append(1)
        if len(calls) == 1:
            time.sleep(0.1)  # the sale is booked and the port invalidated while this read runs
            return {"loss": 0.0, "win": 0.0, "losses": 0, "wins": 0, "floor": "f"}
        return {"loss": -1.5, "win": 0.0, "losses": 1, "wins": 0, "floor": "f"}

    monkeypatch.setattr(BotPort, "_read_ledger", staticmethod(fake_read))
    task = asyncio.create_task(port.refresh_pnl())
    await asyncio.sleep(0.02)
    port.invalidate()  # what a sale does
    await task
    assert len(calls) == 2
    assert port.limit_reached(bot.autotrade_settings.get()) == "daily loss limit"
    await port.refresh_pnl()  # fresh now: no further read inside the 2 s cache
    assert len(calls) == 2


# ------------------------------------------------------------- BTC gap re-check at buy time
def _port(bot):
    return bot._autotrade_port


@pytest.mark.parametrize(
    "side, price, blocked",
    [
        ("UP", 100_030.0, False),  # exactly the minimum, on the right side
        ("UP", 100_029.99, True),  # a cent short
        ("UP", 99_950.0, True),  # the gap is on the DOWN side: an UP buy must not go out
        ("DOWN", 99_970.0, False),
        ("DOWN", 99_970.01, True),
        ("DOWN", 100_050.0, True),  # the gap is on the UP side: a DOWN buy must not go out
    ],
)
def test_gap_blocker_is_side_aware(side, price, blocked):
    bot = _bot(make_market(remaining=90))
    bot.btc.gap_inputs = lambda _market: (price, 100_000.0, "")
    reason = _port(bot).gap_blocker(bot._market, side, bot.autotrade_settings.get())
    assert (reason is not None) is blocked


def test_gap_blocker_blocks_without_data_and_is_off_at_zero():
    bot = _bot(make_market(remaining=90))
    cfg = bot.autotrade_settings.get()
    bot.btc.gap_inputs = lambda _market: (None, None, "BTC price is stale (30s old)")
    assert "stale" in _port(bot).gap_blocker(bot._market, "UP", cfg)

    def boom(_market):
        raise RuntimeError("feed down")

    bot.btc.gap_inputs = boom
    assert _port(bot).gap_blocker(bot._market, "UP", cfg) is not None
    off = cfg.model_copy(update={"min_gap_usd": 0})
    assert _port(bot).gap_blocker(bot._market, "UP", off) is None


async def test_buy_is_blocked_when_the_gap_turns_against_the_side_after_the_decision():
    market = make_market(remaining=90)
    bot = _bot(market)
    state = {"price": 100_100.0}  # the decision sees +100 (UP favourable)
    bot.btc.gap_inputs = lambda _market: (state["price"], 100_000.0, "")
    real_balance = bot._balance_fast

    async def balance_then_btc_drops():  # time passes while the balance is read: BTC falls under the price to beat
        value = await real_balance()
        state["price"] = 99_960.0
        return value

    bot._balance_fast = balance_then_btc_drops
    await bot.start_autotrade()
    _quote(bot, market, 0.91, 0.90)
    await _step(bot, market)
    assert bot.autotrade.last.reason == "OK_BUY"  # the decision was fine ...
    assert _orders() == []  # ... but nothing was sent: the buy-time look found the gap against UP
    error = _port(bot).last_error or ""
    assert "buy blocked" in error and "against" in error


async def test_buy_goes_out_when_the_gap_still_favours_the_side_at_buy_time():
    market = make_market(remaining=90)
    bot = _bot(market)  # gap_inputs: +100 on every call
    await bot.start_autotrade()
    _quote(bot, market, 0.91, 0.90)
    await _step(bot, market)
    assert [(o.side, o.status) for o in _orders()] == [("UP", "FILLED")]

"""BotPort (autotrade/host.py) on a fake bot: sell backoff after failed sells, buy retry gap, holding cache."""

from __future__ import annotations

import time
from types import SimpleNamespace

import pytest

from app.autotrade import host
from app.autotrade.config import AutoTradeConfig


class FakeBot:
    def __init__(self, sell_results=None, balance=100.0):
        self._mode = "paper"
        self._market = SimpleNamespace(market_id="m1", remaining_seconds=lambda: 30.0)
        self.autotrade_settings = SimpleNamespace(get=lambda: AutoTradeConfig())
        self.runtime = SimpleNamespace(get=lambda: SimpleNamespace(sell_floor_tolerance_ticks=1))
        self.data = SimpleNamespace(books=None)
        self.gap = (100_100.0, 100_000.0, "")  # BTC +100 over the price to beat: UP favourable
        self.btc = SimpleNamespace(gap_inputs=lambda _market: self.gap)
        self.logged = []
        self.logs = SimpleNamespace(log=lambda level, source, message, **kw: self.logged.append((level, message)))
        self.sell_calls = []
        self.buy_calls = []
        self.autotrade = SimpleNamespace(cycles=0, entry_seconds_left=None, sell_phase_seconds=lambda s: s)
        self._sell_results = sell_results if sell_results is not None else []
        self._balance = balance
        self.orders = SimpleNamespace(auto_sell=self._auto_sell, auto_buy=self._auto_buy)

    async def _auto_sell(self, market, books, mode, main, side, floor=None):
        self.sell_calls.append(floor)
        return self._sell_results

    async def _auto_buy(self, market, books, mode, main, side, notional, max_price, min_price=0.0):
        self.buy_calls.append((side, notional, max_price))
        return SimpleNamespace(status="FILLED", filled_size=2.0, error=None, reason=None)

    async def _balance_fast(self):
        return self._balance

    def _schedule_broadcast(self):
        pass


def _port(bot, reads=None):
    port = host.BotPort(bot)
    reads = reads if reads is not None else []

    def fake_read(mode, market_id):
        reads.append((mode, market_id))
        return None

    port._read_holding = fake_read  # the real one reads the database
    return port, reads


def _failed(status="REJECTED"):
    return [SimpleNamespace(filled_size=0.0, status=status, error="rate limited", reason="x")]


def _filled():
    return [SimpleNamespace(filled_size=2.0, status="FILLED", error=None, reason=None)]


async def test_failed_sells_back_off_fast_then_slow_and_a_fill_resets():
    bot = FakeBot(sell_results=_failed())
    port, _ = _port(bot)
    for attempt in range(1, host.SELL_FAST_ATTEMPTS + 1):
        port._next_sell_at = 0.0  # pretend the gap has passed
        await port.sell("m1", "UP", "TAKE_PROFIT")
        gap = port._next_sell_at - time.monotonic()
        assert gap == pytest.approx(host.SELL_RETRY_GAP_S, abs=0.1), attempt
    port._next_sell_at = 0.0
    await port.sell("m1", "UP", "TAKE_PROFIT")  # the 6th failure in a row
    assert port._next_sell_at - time.monotonic() == pytest.approx(host.SELL_SLOW_GAP_S, abs=0.1)
    assert "sell rejected" in port.last_error

    bot._sell_results = _filled()
    port._next_sell_at = 0.0
    await port.sell("m1", "UP", "TAKE_PROFIT")
    assert (port._sell_failures, port._next_sell_at, port.last_error) == (0, 0.0, None)


async def test_no_sell_inside_the_backoff_gap():
    bot = FakeBot(sell_results=_failed())
    port, _ = _port(bot)
    await port.sell("m1", "UP", "TAKE_PROFIT")
    await port.sell("m1", "UP", "TAKE_PROFIT")  # inside the 0.25 s gap: no second exchange call
    assert len(bot.sell_calls) == 1


async def test_take_profit_has_a_floor_and_other_sells_do_not():
    bot = FakeBot(sell_results=_filled())
    port, _ = _port(bot)
    await port.sell("m1", "UP", "TAKE_PROFIT")
    await port.sell("m1", "UP", "MANUAL")
    floor, manual = bot.sell_calls
    assert floor == pytest.approx(AutoTradeConfig().sell_price - host.SELL_TICK)
    assert manual is None


async def test_take_profit_floor_follows_the_phase():
    bot = FakeBot(sell_results=_filled())
    bot._market.remaining_seconds = lambda: 80.0  # early phase: sell price 0.96
    port, _ = _port(bot)
    await port.sell("m1", "UP", "TAKE_PROFIT")
    assert bot.sell_calls == [pytest.approx(AutoTradeConfig().early_sell_price - host.SELL_TICK)]


async def test_take_profit_floor_follows_the_entry_phase_not_the_clock():
    bot = FakeBot(sell_results=_filled())  # 30 s left now: late phase, but the position was bought at 60 s
    bot.autotrade = SimpleNamespace(cycles=0, entry_seconds_left=60.0, sell_phase_seconds=lambda s: 60.0)
    port, _ = _port(bot)
    await port.sell("m1", "UP", "TAKE_PROFIT")
    assert bot.sell_calls == [pytest.approx(AutoTradeConfig().early_sell_price - host.SELL_TICK)]


async def test_sell_for_another_market_is_ignored():
    bot = FakeBot(sell_results=_filled())
    port, _ = _port(bot)
    await port.sell("old-market", "UP", "TAKE_PROFIT")
    assert bot.sell_calls == []


async def test_exchange_exception_counts_as_a_failed_sell():
    bot = FakeBot()

    async def boom(*args, **kwargs):
        raise RuntimeError("exchange down")

    bot.orders.auto_sell = boom
    port, _ = _port(bot)
    await port.sell("m1", "UP", "TAKE_PROFIT")
    assert port._sell_failures == 1 and port._next_sell_at > time.monotonic()


async def test_buy_without_balance_is_refused_and_retried_only_after_the_gap():
    bot = FakeBot(balance=1.0)
    port, _ = _port(bot)
    await port.buy("m1", "UP", 2.0, 0.94)
    assert bot.buy_calls == []
    assert "not enough balance" in port.last_error
    assert port._next_buy_at - time.monotonic() == pytest.approx(host.BUY_RETRY_GAP_S, abs=0.1)
    bot._balance = 100.0
    await port.buy("m1", "UP", 2.0, 0.94)  # still inside the gap
    assert bot.buy_calls == []
    port._next_buy_at = 0.0
    await port.buy("m1", "UP", 2.0, 0.94)
    assert bot.buy_calls == [("UP", 2.0, 0.94)]
    assert port.last_error is None


async def test_buy_with_the_gap_against_the_side_is_refused_and_retried_only_after_the_gap():
    bot = FakeBot()
    bot.gap = (99_990.0, 100_000.0, "")  # BTC fell under the price to beat: an UP buy must not go out
    port, _ = _port(bot)
    await port.buy("m1", "UP", 2.0, 0.94)
    assert bot.buy_calls == []
    assert "buy blocked" in port.last_error and "against" in port.last_error
    assert port._next_buy_at - time.monotonic() == pytest.approx(host.BUY_RETRY_GAP_S, abs=0.1)
    bot.gap = (99_950.0, 100_000.0, "")  # now DOWN is favourable by 50: the DOWN buy goes out
    port._next_buy_at = 0.0
    await port.buy("m1", "DOWN", 2.0, 0.94)
    assert bot.buy_calls == [("DOWN", 2.0, 0.94)]


async def test_holding_is_cached_for_the_ttl_and_re_read_when_dirty_or_forced():
    reads = []
    port, _ = _port(FakeBot(), reads)
    await port.refresh("m1")
    await port.refresh("m1")
    assert len(reads) == 1  # second call came from the cache
    assert port.known_empty("m1")

    port.invalidate("m1")
    assert not port.known_empty("m1")  # dirty: unknown until it is re-read
    await port.refresh("m1")
    assert len(reads) == 2

    await port.refresh("m1", force=True)
    assert len(reads) == 3

    # older than the TTL: re-read
    key = ("paper", "m1")
    port._cache[key] = (time.monotonic() - host.CACHE_TTL_S - 1, None)
    await port.refresh("m1")
    assert len(reads) == 4


async def test_invalidate_one_market_leaves_the_others_cached():
    reads = []
    port, _ = _port(FakeBot(), reads)
    await port.refresh("m1")
    bot_market = port._bot._market
    bot_market.market_id = "m2"
    await port.refresh("m2")
    assert len(reads) == 2
    port.invalidate("m1")
    assert port.known_empty("m2") and not port.known_empty("m1")


async def test_cache_stays_small():
    reads = []
    port, _ = _port(FakeBot(), reads)
    for n in range(40):
        await port.refresh(f"m{n}")
    assert len(port._cache) <= 21

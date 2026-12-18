import asyncio

from app.autotrade.config import AutoTradeConfig
from app.autotrade.service import AutoTradeService, Gates, Holding

CFG = AutoTradeConfig(
    min_z=0, vol_spike_ratio=0, min_gap_usd=0, min_history_seconds=0, calm_seconds=0,
    crash_guard_enabled=False, jump_guard_enabled=False, flip_guard_enabled=False, chop_guard_enabled=False,
    gap_trend_guard_enabled=False,
)


class FakePort:
    def __init__(self):
        self.held = None
        self.orders = []

    def position(self, market_id):
        return self.held

    def gates(self):
        return Gates()

    async def buy(self, market_id, side, notional, max_price):
        self.orders.append(("buy", side))
        self.held = Holding(side, notional / 0.9, 0.9)

    async def sell(self, market_id, side, reason):
        self.orders.append(("sell", side))
        self.held = None


def tick(svc, now, ask, left=60):
    bid = round(ask - 0.01, 4)
    svc.observe("m1", now, {"UP": (ask, bid), "DOWN": (0.08, 0.07)})
    return asyncio.run(svc.step("m1", now, left, {"UP": bid, "DOWN": 0.07}))


def make():
    port = FakePort()
    return port, AutoTradeService(port, lambda: CFG)


def test_stopped_by_default_then_one_slot_and_reentry():
    port, svc = make()
    assert tick(svc, 1, 0.91).reason == "AUTOTRADE_STOPPED" and not port.orders
    svc.start()
    tick(svc, 2, 0.91)
    assert tick(svc, 3, 0.92).reason == "SLOT_BUSY"
    tick(svc, 4, 0.99)  # bid 0.98 sells
    assert port.orders == [("buy", "UP"), ("sell", "UP")]
    assert tick(svc, 5, 0.86).reason == "ASK_BELOW_MIN" and svc.cycles == 1
    assert tick(svc, 6, 0.87).buy


def test_stop_keeps_managing_the_open_position():
    port, svc = make()
    svc.start()
    tick(svc, 1, 0.91)
    svc.stop()
    tick(svc, 2, 0.99)
    assert port.orders[-1] == ("sell", "UP")
    tick(svc, 3, 0.91)
    assert len(port.orders) == 2


def test_nothing_after_expiry():
    port, svc = make()
    svc.start()
    tick(svc, 1, 0.91, left=0)
    assert not port.orders
    port.held = Holding("UP", 2, 0.9)
    tick(svc, 2, 0.99, left=0)
    assert not port.orders


def test_early_entry_keeps_the_early_sell_price_after_the_phase_ends():
    port, svc = make()
    svc.start()
    assert tick(svc, 1, 0.88, left=60).buy  # early phase (above 50 s): sell target 0.96
    assert svc.entry_seconds_left == 60
    tick(svc, 2, 0.96, left=45)  # now late, bid 0.95: below 0.96, no sell
    assert port.orders == [("buy", "UP")]
    tick(svc, 3, 0.97, left=40)  # bid 0.96: the early target still holds
    assert port.orders == [("buy", "UP"), ("sell", "UP")]
    tick(svc, 4, 0.50, left=39)  # position closed: the next entry judges its own phase
    assert svc.entry_seconds_left is None and svc.cycles == 1


def test_late_entry_still_sells_at_the_late_price():
    port, svc = make()
    svc.start()
    assert tick(svc, 1, 0.91, left=40).buy
    tick(svc, 2, 0.97, left=39)  # bid 0.96 is below the late target 0.98
    assert port.orders == [("buy", "UP")]
    tick(svc, 3, 0.99, left=38)
    assert port.orders[-1] == ("sell", "UP")


def test_unknown_entry_phase_after_restart_uses_the_current_phase():
    port, svc = make()
    svc.start()
    port.held = Holding("UP", 2, 0.9)  # found open, entry time not known
    tick(svc, 1, 0.97, left=40)
    assert not port.orders and svc.sell_phase_seconds(40) == 40
    tick(svc, 2, 0.97, left=70)  # early now: 0.96 target
    assert port.orders == [("sell", "UP")]

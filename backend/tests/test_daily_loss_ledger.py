"""The daily loss limit adds up the LOSING trades only: a win never pays a loss back."""

from __future__ import annotations

from dataclasses import replace

from app.database.models import Order, Position
from app.database.session import session_scope
from app.execution.base import ExecutionReport, FillPart
from app.risk_manager.manager import RiskManager
from sqlalchemy import select

from .helpers import build_stack, make_config, make_ctx
from .test_risk import signal


def _trade(portfolio, session, key: str, tag_key: str, market: str, buy: float, sell: float, n: int) -> None:
    """One buy + one full sell of 10 shares (paper). tag_key: "s0" strategy stage, "s8" Auto Trade, "s9" one-tap."""
    buy_order = Order(
        order_key=f"paper:{market}:{key}:{tag_key}", client_order_id=f"b{n}", mode="paper", market_id=market,
        side="UP", token_id="up-token", status="FILLED", requested_notional=10.0, requested_price=buy,
    )
    session.add(buy_order)
    session.flush()
    portfolio.apply_report(
        session, "paper", buy_order,
        ExecutionReport(status="FILLED", filled_size=10.0, avg_price=buy, fills=[FillPart(price=buy, size=10.0)]),
    )
    sell_order = Order(
        order_key=f"paper:{market}:{key}:{tag_key}:sell:{n}", client_order_id=f"s{n}", mode="paper",
        market_id=market, side="UP", token_id="up-token", status="FILLED", requested_notional=10.0,
        requested_price=sell,
    )
    session.add(sell_order)
    session.flush()
    portfolio.apply_sell_report(
        session, "paper", sell_order,
        ExecutionReport(status="FILLED", filled_size=10.0, avg_price=sell, fills=[FillPart(price=sell, size=10.0)]),
    )


def test_stage_ledger_books_wins_and_losses_apart_and_leaves_tap_out():
    portfolio = build_stack()["portfolio"]
    with session_scope() as session:
        _trade(portfolio, session, "a", "s0", "m1", 0.50, 0.60, 1)  # +1.00
        _trade(portfolio, session, "b", "s0", "m2", 0.50, 0.47, 2)  # -0.30
        _trade(portfolio, session, "c", "s0", "m3", 0.50, 0.58, 3)  # +0.80
        _trade(portfolio, session, "d", "s0", "m4", 0.50, 0.42, 4)  # -0.80
        _trade(portfolio, session, "e", "s9", "m5", 0.50, 0.10, 5)  # one-tap: manual, never counted
        _trade(portfolio, session, "f", "s8", "m6", 0.50, 0.30, 6)  # Auto Trade: its own ledger
        stage = portfolio.stage_ledger(session, "paper")
        auto = portfolio.auto_ledger(session, "paper")
    assert round(stage["loss"], 6) == -1.10 and stage["losses"] == 2
    assert round(stage["win"], 6) == 1.80 and stage["wins"] == 2
    assert round(auto["loss"], 6) == -2.00 and auto["losses"] == 1


def test_same_position_row_keeps_every_trade_apart():
    """Two cycles in one market and side share a Position row: the win must not hide the loss."""
    portfolio = build_stack()["portfolio"]
    with session_scope() as session:
        _trade(portfolio, session, "a", "s0", "m1", 0.50, 0.70, 1)  # +2.00
        _trade(portfolio, session, "b", "s0", "m1", 0.50, 0.45, 2)  # -0.50
        row = session.execute(select(Position)).scalar_one()
        ledger = portfolio.stage_ledger(session, "paper")
    assert round(row.realized_pnl, 6) == 1.50  # the row alone shows net +1.50 ...
    assert round(ledger["loss"], 6) == -0.50  # ... the ledger still knows about the loss


def test_stage_loss_for_limit_with_and_without_unrealized():
    portfolio = build_stack()["portfolio"]
    with session_scope() as session:
        _trade(portfolio, session, "a", "s0", "m1", 0.50, 0.45, 1)  # -0.50
        assert round(portfolio.stage_loss_for_limit(session, "paper", -0.40, False), 6) == -0.50
        assert round(portfolio.stage_loss_for_limit(session, "paper", -0.40, True), 6) == -0.90
        assert round(portfolio.stage_loss_for_limit(session, "paper", +3.00, True), 6) == -0.50  # a gain adds nothing


def test_risk_manager_daily_loss_ignores_a_net_profit():
    # the day is +2.40 net, but the losing trades add up to 5.00 = the limit: no new buy
    ctx = replace(make_ctx(daily_pnl=2.40), daily_loss=-5.0)
    assert RiskManager().check(signal(), ctx, make_config()).reason == "daily_loss_limit"
    below = replace(make_ctx(daily_pnl=-0.5), daily_loss=-0.5)
    assert RiskManager().check(signal(), below, make_config()).approved is True


def test_risk_manager_profit_target_still_uses_the_net_result():
    ctx = replace(make_ctx(daily_pnl=10.0), daily_loss=-1.0)
    assert RiskManager().check(signal(), ctx, make_config()).reason == "daily_profit_target"


def test_settlement_loss_is_booked_too():
    portfolio = build_stack()["portfolio"]
    with session_scope() as session:
        order = Order(
            order_key="paper:m1:a:s0", client_order_id="b1", mode="paper", market_id="m1", side="UP",
            token_id="up-token", status="FILLED", requested_notional=5.0, requested_price=0.5,
        )
        session.add(order)
        session.flush()
        portfolio.apply_report(
            session, "paper", order,
            ExecutionReport(status="FILLED", filled_size=10.0, avg_price=0.5, fills=[FillPart(price=0.5, size=10.0)]),
        )
        portfolio.settle(session, "paper", "m1", "DOWN")  # the held side lost: -5.00
        ledger = portfolio.stage_ledger(session, "paper")
    assert round(ledger["loss"], 6) == -5.0 and ledger["losses"] == 1

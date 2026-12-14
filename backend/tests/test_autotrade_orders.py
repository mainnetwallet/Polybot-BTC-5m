"""Auto Trade orders: own tag, own sell path, invisible to the other systems' sells."""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app.database.models import Position
from app.database.session import session_scope

from .helpers import books_for, build_stack, make_config, make_market, stage_books


async def test_auto_buy_then_take_profit_with_floor():
    stack = build_stack(make_config(paper_starting_balance=20.0))
    market = make_market(remaining=90)
    books = books_for(market, up_ask=0.91, down_ask=0.09)
    stage_books(stack, market, books)
    manager, config = stack["manager"], stack["config"]

    too_dear = await manager.auto_buy(market, books, "paper", config, "UP", 2.0, 0.90)
    assert too_dear.status == "BLOCKED"
    assert (await manager.auto_buy(market, books, "paper", config, "UP", 2.0, 0.94)).status == "FILLED"
    assert await manager.manual_sell_all(market, books, "paper", config) == []  # not theirs to sell

    books[market.up_token_id].bids = {0.95: 1000.0}
    await manager.auto_sell(market, books, "paper", config, "UP", floor=0.98)
    with session_scope() as session:
        position = session.execute(select(Position)).scalar_one()
    assert (position.tag, position.status) == ("auto", "open")

    books[market.up_token_id].bids = {0.98: 1000.0}
    sold = await manager.auto_sell(market, books, "paper", config, "UP", floor=0.98)
    assert [r.status for r in sold] == ["FILLED"]
    with session_scope() as session:
        position = session.execute(select(Position)).scalar_one()
    assert position.status == "closed" and position.realized_pnl == pytest.approx(0.15, abs=0.05)

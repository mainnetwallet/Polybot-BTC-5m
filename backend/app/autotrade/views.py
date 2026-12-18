"""Read models of Auto Trade for the API and the WebSocket push. Never places an order."""

from __future__ import annotations

import time
from datetime import datetime, timezone

from sqlalchemy import or_, select

from app.autotrade.engine import min_ask_for
from app.autotrade.state import SIDES
from app.database.models import Order, Position
from app.database.session import session_scope
from app.order_manager.manager import OrderManager
from app.portfolio.service import AUTO_STAGE, AUTO_TAG
from app.services.order_outcomes import sell_outcomes, settlement_outcomes

_ARMED = {"OK_BUY", "ASK_BELOW_MIN", "ASK_ABOVE_MAX"}


def _status(running: bool, held: bool, reason: str | None, in_window: bool) -> str:
    if not running:
        return "STOPPED_POSITION_OPEN" if held else "STOPPED"
    if held:
        return "IN_POSITION"
    if not in_window:
        return "WAITING_FOR_WINDOW"
    return "ARMED" if reason is None or reason in _ARMED else "BLOCKED"


def _quote(bot, side: str) -> dict:
    book = bot.data.book_for(side)
    return {"ask": book.best_ask if book else None, "bid": book.best_bid if book else None}


async def compact(bot) -> dict:
    """The small `autotrade` object of the WebSocket push."""
    service, port, cfg = bot.autotrade, bot._autotrade_port, bot.autotrade_settings.get()
    market = bot._market
    holding = None
    seconds_left = None
    if market is not None:
        await port.refresh(market.market_id)
        holding = port.position(market.market_id)
        seconds_left = market.remaining_seconds()
    # the service state belongs to one market: never show the previous market's numbers for a new one
    same = market is not None and service.state.market_id == market.market_id
    last = service.last if same else None
    in_window = seconds_left is not None and seconds_left > 0 and (
        cfg.min_seconds_left < seconds_left <= cfg.window_seconds
    )
    position = None
    if holding is not None:
        bid = _quote(bot, holding.side)["bid"]
        position = {
            "side": holding.side,
            "shares": round(holding.shares, 6),
            "entry_price": round(holding.avg_cost, 6),
            "bid": bid,
            "pnl": None if bid is None or not holding.shares else round((bid - holding.avg_cost) * holding.shares, 6),
            "target": cfg.sell_price_at(service.sell_phase_seconds(seconds_left) if same else seconds_left),
            "pending": holding.pending,
        }
    cycles = service.cycles if same else 0
    return {
        "running": service.running,
        "mode": bot.mode,
        "status": _status(service.running, holding is not None, last.reason if last else None, in_window),
        "reason": last.reason if last else None,
        "side": last.side if last else None,
        "market_id": market.market_id if market else None,
        "seconds_left": seconds_left,
        "window_seconds": cfg.window_seconds,
        "in_window": in_window,
        "next_min_ask": min_ask_for(cycles, cfg, seconds_left),
        "max_ask": cfg.max_ask_at(seconds_left),
        "cycle": cycles + 1,
        "entries": service.entries if same else 0,
        "position": position,
        "last_error": port.last_error,
    }


async def state_payload(bot) -> dict:
    """compact() plus quotes and the guard panel."""
    out = await compact(bot)
    service, cfg = bot.autotrade, bot.autotrade_settings.get()
    now = time.time()
    same = out["market_id"] is not None and service.state.market_id == out["market_id"]
    last = service.last if same else None
    guards = {}
    if last is not None and (service.running or out["position"]):
        for side in SIDES:
            metrics = dict(last.metrics.get(side) or {})
            if not metrics:
                continue
            for key in ("crash", "jump", "flip"):
                metrics[f"{key}_blocked_s"] = round(max(0.0, metrics.pop(f"{key}_until", 0.0) - now), 1)
            samples = service.state.sides[side].samples
            metrics["history_s"] = round(now - samples[0][0], 1) if samples else 0.0
            guards[side] = metrics
    out["quotes"] = {side: _quote(bot, side) for side in SIDES}
    out["guards"] = guards
    return out


def decisions_payload(bot) -> list[dict]:
    """Newest first."""
    return [
        {"time": _iso(datetime.fromtimestamp(t, timezone.utc)), "reason": reason, "side": side, "ask": ask}
        for t, reason, side, ask in reversed(bot.autotrade.decisions)
    ]


def _iso(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.isoformat().replace("+00:00", "Z")


def _stats(closed: list[tuple[str, float]], buys: int) -> dict:
    wins = sum(1 for result, _ in closed if result == "WIN")
    return {
        "trades": buys,
        "closed": len(closed),
        "wins": wins,
        "losses": len(closed) - wins,
        "win_rate": round(wins / len(closed) * 100.0, 2) if closed else None,
        "pnl": round(sum(pnl for _, pnl in closed), 6),
    }


def trades_payload(bot, mode: str, limit: int = 100) -> dict:
    """History, today / all-time stats and cycles per market, from the Auto Trade orders (stage 8).

    A result sits on the SELL, or on the BUY whose shares were held to settlement. "Today" goes by the
    order's time, from the same daily floor as the rest of the bot."""
    with session_scope() as session:
        # only this feature's filled orders leave the database (buy keys end in :s8, sell keys in :s8:sell:<id>);
        # the key check below stays as the exact test
        stage = f":s{AUTO_STAGE}"
        orders = [
            o for o in session.execute(
                select(Order)
                .where(
                    Order.mode == mode,
                    Order.filled_size > 0,
                    or_(Order.order_key.like(f"%{stage}"), Order.order_key.like(f"%{stage}:sell:%")),
                )
                .order_by(Order.id)
            ).scalars()
            if OrderManager._key_stage(o.order_key) == AUTO_STAGE
        ]
        resolutions = dict(session.execute(
            select(Position.market_id, Position.resolution).where(
                Position.mode == mode, Position.tag == AUTO_TAG, Position.resolution.is_not(None)
            )
        ).all())
        floor = bot.portfolio.daily_floor(session, mode)
        key_stage, key_action = OrderManager._key_stage, OrderManager._key_action
        results = {
            **sell_outcomes(orders, key_stage, key_action),
            **settlement_outcomes(orders, key_stage, key_action, resolutions),
        }
        rows, markets = [], {}
        for o in orders:
            action = key_action(o.order_key)
            result, pnl = results.get(o.id, (None, None))
            market = markets.setdefault(o.market_id, {"market_id": o.market_id, "cycles": 0, "pnl": 0.0})
            market["cycles"] += action != "SELL"
            market["pnl"] = round(market["pnl"] + (pnl or 0.0), 6)
            rows.append({
                "id": o.id, "time": _iso(o.created_at), "market_id": o.market_id, "side": o.side,
                "action": "SELL" if action == "SELL" else "BUY", "price": o.avg_fill_price,
                "shares": o.filled_size, "result": result, "pnl": pnl,
            })
        today = {o.id for o in orders if o.created_at.replace(tzinfo=None) >= floor}

    def summary(ids: set[int] | None) -> dict:
        chosen = [r for r in rows if ids is None or r["id"] in ids]
        return _stats(
            [(r["result"], r["pnl"]) for r in chosen if r["result"]],
            sum(r["action"] == "BUY" for r in chosen),
        )

    return {
        "mode": mode,
        "history": rows[::-1][:limit],
        "today": summary(today),
        "all_time": summary(None),
        "markets": list(markets.values())[::-1][:limit],
    }

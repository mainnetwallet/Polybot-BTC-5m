"""/api/autotrade/* routes, added to the authenticated router of api/routes.py."""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, Body, HTTPException, Query

from app.api.schemas import ResetDailyRequest, StartRequest
from app.autotrade import views
from app.autotrade.config import OVERRIDABLE
from app.database.session import session_scope
from app.services.bot import BotError, LiveGateError


def register_routes(router: APIRouter, bot, resolve_mode) -> None:
    def _bad(exc: Exception) -> HTTPException:
        return HTTPException(status_code=400, detail=str(exc))

    @router.get("/autotrade/state")
    async def state() -> dict:
        return await views.state_payload(bot)

    @router.get("/autotrade/settings")
    async def settings() -> dict:
        return bot.autotrade_settings.get().model_dump(exclude={"feature_log_file"})

    @router.patch("/autotrade/settings")
    async def patch_settings(changes: dict[str, Any] = Body(...)) -> dict:
        unknown = sorted(set(changes) - set(OVERRIDABLE))
        if unknown:
            raise HTTPException(status_code=400, detail=f"unknown settings: {', '.join(unknown)[:200]}")
        try:
            with session_scope() as session:
                bot.autotrade_settings.update(session, changes)
        except ValueError as exc:  # includes pydantic's ValidationError
            raise _bad(exc) from exc
        return await settings()

    @router.post("/autotrade/settings/reset")
    async def reset_settings() -> dict:
        with session_scope() as session:
            bot.autotrade_settings.reset(session)
        return await settings()

    @router.post("/autotrade/start")
    async def start(request: StartRequest) -> dict:
        try:
            await bot.start_autotrade(request.confirm_live, request.confirmation_phrase)
        except (LiveGateError, BotError) as exc:
            raise _bad(exc) from exc
        return await views.state_payload(bot)

    @router.post("/autotrade/stop")
    async def stop() -> dict:
        await bot.stop_autotrade()
        return await views.state_payload(bot)

    @router.post("/autotrade/daily/reset")
    async def reset_daily_limit(request: ResetDailyRequest) -> dict:
        """Start today's loss / profit count again from zero, so Auto Trade can be started after a daily limit."""
        if not request.confirm:
            raise HTTPException(status_code=400, detail="confirm must be true")
        try:
            await bot.reset_daily_stats()
        except BotError as exc:
            raise _bad(exc) from exc
        return await views.state_payload(bot)

    @router.post("/autotrade/sell-all")
    async def sell_all() -> dict:
        try:
            await bot.autotrade_sell_all()
        except BotError as exc:
            raise _bad(exc) from exc
        return await views.state_payload(bot)

    @router.get("/autotrade/trades")
    async def trades(mode: str | None = Query(default=None), limit: int = Query(default=100, ge=1, le=500)) -> dict:
        # database work: a thread, so the book / order loop of the bot never waits for the history query
        return await asyncio.to_thread(views.trades_payload, bot, resolve_mode(mode), limit)

    @router.get("/autotrade/decisions")
    async def decisions() -> list[dict]:
        return views.decisions_payload(bot)

"""/api/autotrade/* contract on the real bot (paper), without the app startup (no network)."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.routes import build_router
from app.config.runtime import SettingsService
from app.config.settings import get_settings
from app.database.session import session_scope

from .helpers import make_market
from .test_autotrade_host import _bot, _quote, _step


def _client(bot, settings=None):
    settings = settings or get_settings()
    app = FastAPI()
    app.include_router(build_router(bot, SettingsService(settings), settings, bot.analytics))
    return TestClient(app)


def test_state_start_stop_and_compact_object():
    client = _client(_bot(make_market(remaining=90)))
    state = client.get("/api/autotrade/state").json()
    assert (state["running"], state["status"], state["position"]) == (False, "STOPPED", None)
    assert set(state["quotes"]) == {"UP", "DOWN"}

    assert client.post("/api/autotrade/start", json={}).json()["running"] is True
    assert client.get("/api/state").json()["autotrade"]["running"] is True
    assert client.post("/api/autotrade/stop").json()["running"] is False


def test_start_is_refused_with_the_kill_switch():
    bot = _bot(make_market(remaining=90))
    bot._kill_switch = True
    assert _client(bot).post("/api/autotrade/start", json={}).status_code == 400
    assert bot.autotrade.running is False


def test_settings_patch_validation_and_reset():
    client = _client(_bot(make_market(remaining=90)))
    assert client.get("/api/autotrade/settings").json()["max_ask"] == 0.94
    assert "feature_log_file" not in client.get("/api/autotrade/settings").json()
    assert client.patch("/api/autotrade/settings", json={"trade_amount_usdc": 3}).json()["trade_amount_usdc"] == 3
    for bad in ({"max_ask": 0.99}, {"entry_min_ask": 0.95}, {"feature_log_file": "x"}, {"nope": 1}, {}):
        assert client.patch("/api/autotrade/settings", json=bad).status_code == 400, bad
    assert client.post("/api/autotrade/settings/reset").json()["trade_amount_usdc"] == 2


async def test_sell_all_trades_decisions_and_analytics():
    market = make_market(remaining=90)
    bot = _bot(market)
    await bot.start_autotrade()
    _quote(bot, market, 0.91, 0.90)
    await _step(bot, market)
    client = _client(bot)

    position = client.get("/api/autotrade/state").json()["position"]
    assert position["side"] == "UP" and position["shares"] > 0 and position["target"] == 0.96

    await bot.stop_autotrade()
    assert client.get("/api/autotrade/state").json()["status"] == "STOPPED_POSITION_OPEN"
    assert client.post("/api/autotrade/sell-all").json()["position"] is None
    assert client.post("/api/autotrade/sell-all").status_code == 400  # nothing left

    trades = client.get("/api/autotrade/trades").json()
    assert [row["action"] for row in trades["history"]] == ["SELL", "BUY"]
    assert trades["all_time"]["trades"] == 1 and trades["all_time"]["closed"] == 1
    assert trades["today"] == trades["all_time"]
    assert trades["markets"][0]["cycles"] == 1
    assert client.get("/api/autotrade/decisions").json()[-1]["reason"] == "OK_BUY"
    with session_scope() as session:
        assert bot.analytics.summary(session, "paper")["autotrade"]["closed_trades"] == 1


def test_routes_need_the_token_when_one_is_set():
    settings = get_settings().model_copy(update={"api_token": "secret-test-token"})
    client = _client(_bot(make_market(remaining=90)), settings)
    assert client.get("/api/autotrade/state").status_code == 401
    assert client.post("/api/autotrade/start", json={}).status_code == 401
    ok = client.get("/api/autotrade/state", headers={"x-api-key": "secret-test-token"})
    assert ok.status_code == 200


def test_daily_reset_route_needs_confirm_and_clears_the_limit():
    bot = _bot(make_market(remaining=90))
    client = _client(bot)
    assert client.post("/api/autotrade/daily/reset", json={}).status_code == 400
    state = client.post("/api/autotrade/daily/reset", json={"confirm": True})
    assert state.status_code == 200
    assert state.json()["running"] is False

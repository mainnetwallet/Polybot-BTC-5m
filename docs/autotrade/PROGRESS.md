# Auto Trade progress
Branch: feature/auto-trade | PR: https://github.com/mainnetwallet/Polybot-BTC-5m/pull/34

## Milestones
- [x] M0 recon + docs
- [x] M1 config (autotrade/config.py, .env.example, tests)
- [x] M2 pure engine (autotrade/{state,guards,engine}.py, 14a-i tests)
- [ ] M3 bot integration
  - [x] service.py: independent run state, slot, cycles, exits (port interface) + tests
  - [x] portfolio: AUTO_STAGE=8 / AUTO_TAG="auto", excluded from stage limits and PnL
  - [x] order_manager: auto_buy / auto_sell (stage 8) + test
  - [x] autotrade/host.py: BotPort (holding cache, gates, BTC view, buy/sell with retry gaps) - WIP, not wired yet
  - [x] isolation leaks closed: trades_today, _risk_context exposure, sellable rows skip tag auto
  - [x] bot.py hooks WRITTEN (autotrade_settings/service/port in __init__, load in initialize, _autotrade_on_book -> worker -> _autotrade_step, 0.5 s/0.1 s loop, start_autotrade/stop_autotrade, switch_mode refuses while Auto Trade runs). Existing suite still green, hooks NOT yet covered by tests
  - [ ] tests/test_autotrade_host.py (fake bot) + bot-level independence tests (scenario 12), pattern: tests/test_stage0.py _running_bot
- [ ] M3b feature log + report
- [ ] M4 API/WS/analytics
- [ ] M5 web
- [ ] M6 desktop
- [ ] M7 Android
- [ ] M8 docs
- [ ] M9 regression

## Last completed step
M3: services/bot.py hooks written (commit 0f870cd, LOCAL ONLY: push failed, no git credentials in the sandbox).
## Next step
1. tests/test_autotrade_host.py: BotPort with a fake bot (holding cache, gates, 429 backoff) + bot-level tests built like tests/test_stage0.py::_running_bot, with bot._status = "STOPPED": start_autotrade, feed books, `await bot._autotrade_step(market)`: buys at 0.91 inside 100 s, sells at bid 0.98, main bot stays STOPPED; reverse case (main RUNNING, Auto Trade stopped -> never buys); stop with open position still sells; fresh bot is stopped.
2. Check `_apply_resolution` (bot.py ~2358) settles tag "auto" positions at expiry.
3. Then M3b (feature log + scripts/autotrade_filter_report.py), M4 API/WS (also needs `autotrade_sell_all`).
## Decisions & open questions
See SPEC.md.
## How to run tests
cd backend && python -m pytest -q ; cd frontend && npm ci && npm run build ; cd android && ./gradlew testDebugUnitTest
## Known issues
- Main-bot Stop in live mode calls cancel_live_orders() for ALL open live orders, auto ones included (auto orders are FOK/FAK, so normally nothing rests). Documented, not changed.
- host.py uses `bot.autotrade_settings` and `bot._schedule_broadcast`: the first does not exist on TradingBot yet (added in the bot.py hook step).
- 429 backoff for auto sells lives in host.py (SELL_RETRY_GAP_S / SELL_SLOW_GAP_S); untested until the host tests exist.

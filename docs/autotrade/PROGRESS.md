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
  - [ ] bot.py hooks (service wiring, _on_book, 0.5 s loop, kill switch / mode switch) + tests/test_autotrade_host.py
- [ ] M3b feature log + report
- [ ] M4 API/WS/analytics
- [ ] M5 web
- [ ] M6 desktop
- [ ] M7 Android
- [ ] M8 docs
- [ ] M9 regression

## Last completed step
M3: autotrade/host.py (BotPort implementing Port) written and importable; recovered from an unpushed commit of the previous chat. Nothing imports it yet.
## Next step
1. services/bot.py hooks (small, additive): create `self.autotrade_settings` (AutoTradeSettingsService, load in initialize()) and `self.autotrade = AutoTradeService(BotPort(self), self.autotrade_settings.get)`; in `_on_book` call `observe()` always and `step()` (after `port.refresh()`), also while the main bot is STOPPED; 0.5 s tick; `_on_market` reset; settlement. Check ~line 2755 (tag -> stage mapping) so "auto" rows are not treated as stages.
2. Gating: `_manual_can_submit` / `live_engine.block_new_orders` on main-bot stop must not block Auto Trade while it runs (auto_buy already uses `_manual_submission_allowed`).
3. tests/test_autotrade_host.py with a fake bot (host.py docstring refers to it); independence tests (scenario 12).
## Decisions & open questions
See SPEC.md.
## How to run tests
cd backend && python -m pytest -q ; cd frontend && npm ci && npm run build ; cd android && ./gradlew testDebugUnitTest
## Known issues
- host.py uses `bot.autotrade_settings` and `bot._schedule_broadcast`: the first does not exist on TradingBot yet (added in the bot.py hook step).
- 429 backoff for auto sells lives in host.py (SELL_RETRY_GAP_S / SELL_SLOW_GAP_S); untested until the host tests exist.

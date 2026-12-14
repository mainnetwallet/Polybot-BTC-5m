# Auto Trade progress
Branch: feature/auto-trade | PR: https://github.com/mainnetwallet/Polybot-BTC-5m/pull/34

## Milestones
- [x] M0 recon + docs
- [x] M1 config (autotrade/config.py, .env.example, tests)
- [x] M2 pure engine (autotrade/{state,guards,engine}.py, 14a-i tests)
- [ ] M3 bot integration
  - [x] service.py: independent run state, slot, cycles, exits (port interface) + tests
  - [x] portfolio: AUTO_STAGE=8 / AUTO_TAG="auto", excluded from stage limits and PnL
  - [ ] host adapter (Port) in bot.py / order_manager / portfolio
- [ ] M3b feature log + report
- [ ] M4 API/WS/analytics
- [ ] M5 web
- [ ] M6 desktop
- [ ] M7 Android
- [ ] M8 docs
- [ ] M9 regression

## Last completed step
M3 part 1: backend/app/autotrade/service.py + tests/test_autotrade_service.py; full suite green.
## Next step
M3 part 2:
1. DONE (portfolio tag). Still check services/bot.py lines ~2755 (tag -> stage mapping) so auto rows are not treated as stages.
2. order_manager/manager.py: buy path modelled on tap_buy (stage 8, max_price = AT max_ask, FOK); sell via _handle_stage_exit(manual_side=...) with floor 0.98 - SELL_FLOOR_TOLERANCE_TICKS and existing retries (do not add stage 8 to the "stages" sell-all scope; exclude it from strategy entries near the TAP_STAGE filters, partial top-up, MAX_OPEN_POSITIONS).
3. new autotrade/host.py implementing Port; small hooks in services/bot.py: _on_book (observe + step, even when main bot STOPPED), 0.5 s tick, _on_market, live-engine gating (stop_bot calls live_engine.block_new_orders), settlement.
4. Feed / discovery start in bot.initialize: verify they run regardless of main-bot status.
## Decisions & open questions
See SPEC.md.
## How to run tests
cd backend && python -m pytest -q ; cd frontend && npm ci && npm run build ; cd android && ./gradlew testDebugUnitTest
## Known issues
none

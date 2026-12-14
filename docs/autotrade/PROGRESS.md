# Auto Trade progress
Branch: feature/auto-trade | PR: https://github.com/mainnetwallet/Polybot-BTC-5m/compare/main...feature/auto-trade

## Milestones
- [x] M0 recon + docs
- [x] M1 config (autotrade/config.py, .env.example, tests)
- [x] M2 pure engine (autotrade/{state,guards,engine}.py, 14a-i tests)
- [ ] M3 bot integration
- [ ] M3b feature log + report
- [ ] M4 API/WS/analytics
- [ ] M5 web
- [ ] M6 desktop
- [ ] M7 Android
- [ ] M8 docs
- [ ] M9 regression

## Last completed step
M2 pure engine; full backend suite green.
## Next step
M3: backend/app/autotrade/service.py (independent Start/Stop, slot, entries/cycles, market reset, exits). First read backend/app/services/bot.py (start/stop gating of feed/discovery/engines, tap-buy and sell paths, book-event + tick), order_manager, paper_trading, live_trading, buy_guard, database/models + migration 0003_position_tag. Pass stale/kill/guard/daily flags into engine.Snapshot; build BtcView with guards.btc_view.
## Decisions & open questions
See SPEC.md.
## How to run tests
cd backend && python -m pytest -q ; cd frontend && npm ci && npm run build ; cd android && ./gradlew testDebugUnitTest
## Known issues
none

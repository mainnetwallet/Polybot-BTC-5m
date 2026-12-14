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
  - [ ] host adapter (Port) in bot.py / order_manager / portfolio
- [ ] M3b feature log + report
- [ ] M4 API/WS/analytics
- [ ] M5 web
- [ ] M6 desktop
- [ ] M7 Android
- [ ] M8 docs
- [ ] M9 regression

## Last completed step
M3: portfolio tag + order_manager auto_buy / auto_sell; full backend suite green.
## Next step
1. new autotrade/host.py implementing Port: buy -> manager.auto_buy(...), sell -> manager.auto_sell(..., floor=sell_price - SELL_FLOOR_TOLERANCE_TICKS*tick for take_profit, None for stop_loss); position() from the tag "auto" row + open/unknown s8 orders (pending=True).
2. services/bot.py hooks: _on_book (observe + step, even when main bot STOPPED), 0.5 s tick, _on_market, settlement. Check ~line 2755 (tag -> stage mapping) so "auto" rows are not treated as stages.
3. Gating: _manual_submission_allowed / live_engine.block_new_orders on main-bot stop must not block Auto Trade while it runs. Feed/discovery must run with the main bot STOPPED.
## Decisions & open questions
See SPEC.md.
## How to run tests
cd backend && python -m pytest -q ; cd frontend && npm ci && npm run build ; cd android && ./gradlew testDebugUnitTest
## Known issues
- auto_sell uses the manual-sell path: no 429 backoff between retries yet (add in host.py).

# Auto Trade progress
Branch: feature/auto-trade | PR: https://github.com/mainnetwallet/Polybot-BTC-5m/pull/34

## Milestones
- [x] M0 recon + docs
- [x] M1 config (autotrade/config.py, .env.example, tests)
- [x] M2 pure engine (autotrade/{state,guards,engine}.py, 14a-i tests)
- [x] M3 bot integration (backend done, see sub-steps)
  - [x] service.py: independent run state, slot, cycles, exits (port interface) + tests
  - [x] portfolio: AUTO_STAGE=8 / AUTO_TAG="auto", excluded from stage limits and PnL
  - [x] order_manager: auto_buy / auto_sell (stage 8) + test
  - [x] autotrade/host.py: BotPort (holding cache, gates, BTC view, buy/sell with retry gaps) - WIP, not wired yet
  - [x] isolation leaks closed: trades_today, _risk_context exposure, sellable rows skip tag auto
  - [x] bot.py hooks WRITTEN (autotrade_settings/service/port in __init__, load in initialize, _autotrade_on_book -> worker -> _autotrade_step, 0.5 s/0.1 s loop, start_autotrade/stop_autotrade, switch_mode refuses while Auto Trade runs). Existing suite still green, hooks NOT yet covered by tests
  - [x] tests/test_autotrade_host.py: bot-level independence (scenario 12), buy/sell/re-entry, stop with open position, kill switch, stale book, expiry, settlement of tag auto (9 tests, paper engine)
  - [ ] BotPort unit tests with a fake bot (429 sell backoff, holding cache TTL) - optional, do before M9
- [ ] M3b feature log + report
- [ ] M4 API/WS/analytics
- [ ] M5 web
- [ ] M6 desktop
- [ ] M7 Android
- [ ] M8 docs
- [ ] M9 regression

## Last completed step
M3: tests/test_autotrade_host.py written and green; `_apply_resolution` -> portfolio.settle verified to settle tag auto positions.
## Next step
1. M3b: feature log writer (data/autotrade_features.csv, columns in SPEC G6) hooked into the per-second path, scripts/autotrade_filter_report.py, .gitignore entry, tests 14j, short README note.
2. M4: API (/api/autotrade/state|settings|start|stop|sell-all|trades|decisions), WS `autotrade` object, analytics filter; bot.autotrade_sell_all() is still missing.
## Decisions & open questions
See SPEC.md.
## How to run tests
cd backend && python -m pytest -q ; cd frontend && npm ci && npm run build ; cd android && ./gradlew testDebugUnitTest
## Known issues
- Main-bot Stop in live mode calls cancel_live_orders() for ALL open live orders, auto ones included (auto orders are FOK/FAK, so normally nothing rests). Documented, not changed.
- 429 backoff for auto sells lives in host.py (SELL_RETRY_GAP_S / SELL_SLOW_GAP_S); still untested directly (only the happy paths are covered).
- tests/test_api.py cannot run in the cloud sandbox (app startup reaches clob.polymarket.com, host blocked): run it on a normal machine / CI.

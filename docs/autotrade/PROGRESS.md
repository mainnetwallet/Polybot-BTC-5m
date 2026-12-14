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
- [x] M3b feature log + report (autotrade/featurelog.py, scripts/autotrade_filter_report.py, test 14j, README note)
- [x] M4 API/WS/analytics (autotrade/{api,views}.py, bot.autotrade_sell_all, `autotrade` in the WS snapshot, analytics `autotrade` key, tests/test_autotrade_api.py)
- [ ] M5 web (WIP)
  - [x] types.ts, client.ts `api.autotrade.*`, lib/autotrade.ts (reasons, settings schema, validation), IconAutoTrade, nav entry + route (stub page)
  - [x] hooks/useAutoTrade.ts (polls state 1 s, decisions 2 s, trades 10 s + on dataVersion; start/stop/sellAll/save/reset)
  - [x] components/autotrade/AutoTradeHeader (own Start/Stop, status chip, start confirm, live phrase), LivePanel (countdown, window bar, ask/bid band), PositionCard
  - [x] components/autotrade/GuardPanel, DecisionFeed, SettingsForm, TradeHistory; pages/AutoTrade.tsx composes all sections (tsc clean)
  - [ ] analytics breakdown on web (autotrade filter, backend key `autotrade` already exists)
  - [ ] build: `npm run build`, then replace backend/app/static with frontend/dist (index.html + assets/, remove old hashed assets)
- [ ] M6 desktop
- [ ] M7 Android
- [ ] M8 docs
- [ ] M9 regression

## Last completed step
M5: all Auto Trade page components written and composed, `tsc --noEmit` clean. Backend suite green (re-run at resume).
## Next step
M5: (1) analytics breakdown on web (frontend/src/pages/Analytics.tsx), (2) `npm run build` and sync backend/app/static with frontend/dist following the repo convention, then M6 desktop.
API used by M5-M7: GET state|settings|trades|decisions, PATCH settings, POST settings/reset|start|stop|sell-all (all under /api/autotrade). State has running, status (STOPPED, STOPPED_POSITION_OPEN, IN_POSITION, WAITING_FOR_WINDOW, ARMED, BLOCKED), reason, position, quotes, guards.
## Decisions & open questions
See SPEC.md.
- Trade history and stats are computed per order (a result sits on the SELL, or on the BUY held to settlement); analytics `autotrade` counts closed positions.
- The Sell button does not stop Auto Trade: while it runs it may re-enter if the rules match.
- The calm-wait, guard and decision values are in memory only.
## How to run tests
cd backend && python -m pytest -q ; cd frontend && npm ci && npm run build ; cd android && ./gradlew testDebugUnitTest
## Known issues
- Main-bot Stop in live mode calls cancel_live_orders() for ALL open live orders, auto ones included (auto orders are FOK/FAK, so normally nothing rests). Documented, not changed.
- 429 backoff for auto sells lives in host.py (SELL_RETRY_GAP_S / SELL_SLOW_GAP_S); still untested directly (only the happy paths are covered).
- tests/test_api.py cannot run in the cloud sandbox (app startup reaches clob.polymarket.com, host blocked): run it on a normal machine / CI.

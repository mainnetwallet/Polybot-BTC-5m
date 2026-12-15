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
- [x] M5 web
  - [x] types.ts, client.ts `api.autotrade.*`, lib/autotrade.ts (reasons, settings schema, validation), IconAutoTrade, nav entry + route (stub page)
  - [x] hooks/useAutoTrade.ts (polls state 1 s, decisions 2 s, trades 10 s + on dataVersion; start/stop/sellAll/save/reset)
  - [x] components/autotrade/AutoTradeHeader (own Start/Stop, status chip, start confirm, live phrase), LivePanel (countdown, window bar, ask/bid band), PositionCard
  - [x] components/autotrade/GuardPanel, DecisionFeed, SettingsForm, TradeHistory; pages/AutoTrade.tsx composes all sections (tsc clean)
  - [x] analytics breakdown on web (additive Auto Trade section, existing numbers untouched)
  - [x] build: `npm run build`, backend/app/static replaced with frontend/dist (rm -rf static; cp -r dist static)
- [x] M6 desktop
  - [x] bot-client.js (slim keeps `autotrade`; autoStart/autoStop/autoSell/autoDecisions), main.js IPC + `view` config, preload bridge
  - [x] renderer: tab strip (One-tap | Auto Trade, remembered in config `view`), Auto Trade view (chip, own Start/Stop with arm-click + live phrase, window bar, ask/bid band, position + Sell, decision feed), styles
  - [x] dev mock server (autotrade endpoints + /mock/seek) + selftest (`NODE_PATH=<dir with ws> node dev/selftest.js` passes), desktop/README
  - note: the compact WS `autotrade` object has no guard details, so the desktop tab shows status, band, position and the decision feed; the full guard panel and the settings form are web + Android only
- [x] M7 Android (written and reviewed by hand; first compile + `testDebugUnitTest` happen in CI because the sandbox has no Android SDK / Gradle access)
  - [x] data/model/AutoTradeModels.kt, Snapshot.autotrade (additive), BotApi.autoTrade* methods
  - [x] domain/AutoTradeLogic.kt (reason texts, status chip, settings spec + validate + diff), ui/autotrade/AutoTradeViewModel.kt (registered in GraphVmFactory)
  - [x] ui/autotrade/AutoTradeScreen.kt + AutoTradeSections.kt (header with own Start/Stop, live panel, position, guards, decisions, history, settings form), nav entry (Dest.AutoTrade "Auto", 6th bar item, dot while a position is open)
  - [x] fixtures (real backend output: autotrade_*.json, state_autotrade.json) + AutoTradeModelsTest + AutoTradeLogicTest
  - [x] AutoTradeViewModelTest (real BotApi/ApiClient on a fake transport), android/README section
- [x] M8 docs (README "Auto Trade" section, android/README, desktop/README, .env.example comments)
- [ ] M9 regression

## Last completed step
M7 + M8: Android Auto Trade tab (models, BotApi, pure logic, ViewModel, screen, 6th nav item, fixtures, tests) and the README / android README sections. Backend suite green (tests/test_api.py excluded, needs the network). The Kotlin has NOT been compiled yet (no Android SDK / Gradle access in the sandbox): CI on the PR is the first compile.
## Next step
M9 regression: (1) check the GitHub Actions result of the PR (android job compiles the new Kotlin and runs testDebugUnitTest; fix any compile error first, files: android/app/src/main/kotlin/.../ui/autotrade/*.kt, domain/AutoTradeLogic.kt, data/model/AutoTradeModels.kt, ui/main/MainScaffold.kt); (2) optional BotPort fake-bot tests (host.py 429 backoff, holding cache TTL); (3) run `cd frontend && npm ci && npm run build` and confirm backend/app/static matches the build; (4) paper-mode smoke test (backend + mock market) of start / buy / sell / stop-with-position; (5) mark the PR ready for review (`gh pr ready`), do not merge.
API used by M5-M7: GET state|settings|trades|decisions, PATCH settings, POST settings/reset|start|stop|sell-all (all under /api/autotrade). State has running, status (STOPPED, STOPPED_POSITION_OPEN, IN_POSITION, WAITING_FOR_WINDOW, ARMED, BLOCKED), reason, position, quotes, guards.
## Decisions & open questions
See SPEC.md.
- Trade history and stats are computed per order (a result sits on the SELL, or on the BUY held to settlement); analytics `autotrade` counts closed positions.
- The Sell button does not stop Auto Trade: while it runs it may re-enter if the rules match.
- The calm-wait, guard and decision values are in memory only.
## How to run tests
cd backend && python -m pytest -q ; cd frontend && npm ci && npm run build ; cd android && ./gradlew testDebugUnitTest
## Known issues
- Gradle/Android SDK cannot run in the cloud sandbox (services.gradle.org, maven and google are blocked): the Kotlin is reviewed by hand, CI is the first compile.
- Main-bot Stop in live mode calls cancel_live_orders() for ALL open live orders, auto ones included (auto orders are FOK/FAK, so normally nothing rests). Documented, not changed.
- 429 backoff for auto sells lives in host.py (SELL_RETRY_GAP_S / SELL_SLOW_GAP_S); still untested directly (only the happy paths are covered).
- tests/test_api.py cannot run in the cloud sandbox (app startup reaches clob.polymarket.com, host blocked): run it on a normal machine / CI.

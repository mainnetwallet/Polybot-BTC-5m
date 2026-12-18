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
  - [x] tests/test_autotrade_port.py: BotPort on a fake bot (sell backoff fast/slow + reset, no sell inside the gap, take-profit floor, buy retry gap, holding cache TTL/dirty/force)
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
- [x] M9 regression: backend pytest green, `npm ci && npm run build` green and identical to backend/app/static, Android CI green (lint, 206+ unit tests, release APK), desktop selftest green. Paper-mode behaviour is covered by the integration tests (tests/test_autotrade_host.py, test_autotrade_api.py); a manual full-stack smoke test and a look at the Android UI on a device were NOT possible in the cloud sandbox (Polymarket host blocked, no emulator): owner to try Auto Trade in paper mode once

## Last completed step
Full PR review: fixed buy guard and global daily loss stop with Auto Trade alone, live reconcile while Auto Trade is active, entry floor at order time, paper reset while running, Auto Trade rows on the main pages (tests in tests/test_autotrade_host.py).
Then (owner request): stop-loss default 30% on backend, web, Android, .env.example and the filter report.
Then (owner request): stop-loss default lowered to 15%; web static bundle rebuilt.
Then (owner request): min history 2 s, crash guard 0.10 / 5 s, jump minimum 0.05.
Then (owner request): Auto Trade daily loss limit 1 USDC; the limit is re-judged right after a sell.
Then (owner request, branch fix/auto-trade-bugs-perf): speed pass. Price history windows use bisect (observe 4x, step 4x faster, same results, tests/test_autotrade_state_windows.py); `_schedule_broadcast` merges bursts into one snapshot pass; GET /api/autotrade/trades filters in SQL and runs in a thread (it used to read every order and block the event loop); web hook has one request of a kind at a time and a 400 ms debounce on the history reload; static bundle rebuilt. Android Kotlin not touched (no compile in the sandbox).
Bug fixed on the way: a daily-limit read (`refresh_pnl`) that was already running when a sale was booked stamped its older ledger as fresh, so a buy within 2 s could ignore a loss that should have tripped the limit (this also made test_daily_limit_* / test_daily_reset_* flaky, about half of the runs failed). Now a generation counter makes such a read run again (regression test in tests/test_autotrade_host.py).
Then (owner request): GAP TREND GUARD. No UP buy while the gap (TWAP60 - price to beat) falls over the last 5 s, no DOWN buy while it rises (veto GAP_TREND_AGAINST; trend = price change since the price to beat is fixed; no trend data = NO_BTC_DATA). Settings AT_GAP_TREND_GUARD_ENABLED=true, AT_GAP_TREND_LOOKBACK_SECONDS=5, AT_GAP_TREND_MIN_MOVE_USD=0 on backend, web (own settings group + guard panel row), Android (settings group, reason text), .env.example, SPEC H2; feature log has a gap_trend column (an older log file with another header is renamed, not mixed); static bundle rebuilt; tests in tests/test_autotrade_engine.py.
## Next step
Owner: (1) start the backend + dashboard in PAPER mode, open the Auto Trade page on web / desktop / the Android APK from the PR's CI run and press Start for a few markets; (2) look at the decision feed and the guard panel; (3) after a few hundred rounds run scripts/autotrade_filter_report.py and tune the AT_* numbers; (4) merge the PR when happy. Nothing else is pending.
## Decisions & open questions
See SPEC.md.
- Trade history and stats are computed per order (a result sits on the SELL, or on the BUY held to settlement); analytics `autotrade` counts closed positions.
- The Sell button does not stop Auto Trade: while it runs it may re-enter if the rules match.
- The calm-wait, guard and decision values are in memory only.
## How to run tests
cd backend && python -m pytest -q ; cd frontend && npm ci && npm run build ; cd android && ./gradlew testDebugUnitTest
## Known issues
- Open for the owner: the desktop tab has no guard panel, settings form or trade history; the flip block lasts 30 s (lookback) although the spec text says 15 s; AT_MAX_DAILY_LOSS defaults to 1 USDC.
- Gradle/Android SDK cannot run in the cloud sandbox (services.gradle.org, maven and google are blocked): the Kotlin is reviewed by hand, CI is the first compile.
- Main-bot Stop in live mode calls cancel_live_orders() for ALL open live orders, auto ones included (auto orders are FOK/FAK, so normally nothing rests). Documented, not changed.
- tests/test_api.py was run on 2026-12-15 in a later cloud session and passed; the rest of the backend suite passed too. The GitHub workflows seen on PR #34 build Android and desktop only, so run pytest by hand.

Then (owner request): GAP TREND GUARD reworked. The trend is now a fitted slope over the lookback ticks (not newest minus oldest), and the veto is a projected gap: the adverse rate is projected over min(seconds left, 30 s) and GAP_TREND_AGAINST only fires when that would put the gap below AT_MIN_GAP_USD (0 = below the price to beat). No new settings; AT_GAP_TREND_MIN_MOVE_USD stays as a noise floor. Tests in tests/test_autotrade_engine.py.

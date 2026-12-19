# Auto Trade spec (source of truth)

New, fully separate auto-trading system. Existing behaviour (stages 0-3, one-tap buy, buy guards, Telegram, analytics, Android) must not change; existing tests pass UNCHANGED. Paper mode only for testing; never enable live.

## Workflow rules
One branch `feature/auto-trade`, one draft PR "Auto Trade (separate auto-trading system)" into main. Never force-push, never merge, never commit to main. Commit + push after every small step (`autotrade(Mx): ...`), PROGRESS.md in the same commit. No tokens or secrets in URLs, files, commits, logs.

## Isolation
- New modules: backend/app/autotrade/ (config, state, guards, engine, service), frontend/src/pages/AutoTrade.tsx + components/autotrade/, android .../ui/autotrade/. Edits to shared files small and additive.
- Position tag `autotrade`: excluded from MAX_OPEN_POSITIONS, DUPLICATE_POLICY, CONFLICT_POLICY, stage stop-loss, "Sell all", "Sell all tap". Own "Sell all autotrade".
- Shared safety applies to buys: kill switch, buy-guard breaker, stale book (STALE_DATA_MAX_AGE_MS), balance, daily-loss halts, paper/live gating, no orders after expiry, idempotency / per-market locks.
- Own Start/Stop, independent of the main bot. STOPPED by default and after restart. Market data / discovery / engines run when EITHER is running. Stop = no new buys; an open position is still sold / settled.
- Decision logic is a PURE function (snapshot + state -> decision + reason). JSON changes additive only. Analytics gets an autotrade breakdown without changing existing numbers.

## Strategy
Prices are USDC/share. Evaluate on every book event and a 0.5 s tick.
- A. Window: AT_MIN_SECONDS_LEFT < seconds_left <= AT_WINDOW_SECONDS. Price history recorded for the WHOLE market.
- B. Entry: best ask in [min_ask, AT_MAX_ASK] and all guards pass -> FOK buy at once, limit never above AT_MAX_ASK. min_ask = AT_ENTRY_MIN_ASK (0.90) first entry; AT_REENTRY_MIN_ASK (0.87) for EVERY re-entry. shares = amount / ask.
- C. Exit: best bid >= AT_SELL_PRICE -> FAK sell, floor AT_SELL_PRICE - SELL_FLOOR_TOLERANCE_TICKS, reuse the existing take-profit sell path and retries. Else hold to settlement. AT_STOP_LOSS_PCT (0 = off).
- D. One open/in-flight position per market. Unlimited sequential buys (AT_MAX_ENTRIES_PER_MARKET 0). Partial fill is the position, no top-up. Both sides qualify -> buy neither.
- E. Crash: max ask over lookback - ask >= AT_CRASH_DROP -> block that side for cooldown (re-trip extends).
- F. Flip: other side ask >= AT_FLIP_OTHER_SIDE_MIN within lookback -> block both until last such sample + cooldown.
- G1. Chop: ask resampled to 0.5 s grid (forward fill) over AT_CHOP_WINDOW_SECONDS; path = sum |steps|, ER = |net| / path (path 0 = calm). Choppy if (path >= MIN_PATH and ER < MAX_ER) or swings >= MAX_SWINGS. Swing = zig-zag reversal >= MIN_MOVE then >= that back.
- G2. ask - bid > AT_MAX_SPREAD -> blocked (0 = off).
- G3. z from the existing model in strategy/hint.py (no second model): z = favourable gap / (sigma * sqrt(seconds_left)) >= AT_MIN_Z. The guard panel shows z with the gap that AT_MIN_Z needs right now (metric `z_gap_needed`, USD) and each row blocks only for its own reason (NO_BTC_DATA is shared between the BTC guards). sigma_short / sigma_long >= AT_VOL_SPIKE_RATIO -> VOL_SPIKE. Missing BTC data -> NO_BTC_DATA. Log z and ratio.
- G4. Jump: adverse ask move >= AT_JUMP_MIN_MOVE within lookback AND >= AT_JUMP_Z x median |0.5 s change| of the previous 30 s. Same cooldown as crash.
- G5. A veto applies at once. After the last veto, need AT_CALM_SECONDS with ask range <= AT_CALM_RANGE and no veto (WAITING_CALM). History < AT_MIN_HISTORY_SECONDS -> NO_HISTORY.
- G6. Feature log: one row per second per side while seconds_left <= window + 20: timestamp, market id, seconds_left, side, ask, bid, spread, path, ER, swings, z, gap trend, sigma ratio, jump/crash/flip flags, reason, would_buy_ignoring_filters; plus winner on settlement. scripts/autotrade_filter_report.py compares filtered vs unfiltered (trades, win rate, PnL, per filter).
- H. AT_MIN_GAP_USD > 0: require Chainlink TWAP gap; missing data blocks. The guard panel (web, Android) shows the live gap in each side's favour (metric `gap`, USD, positive = BTC on that side's side) with the GAP_TOO_SMALL veto.
- H2. GAP TREND GUARD (AT_GAP_TREND_GUARD_ENABLED, default on). gap = Chainlink TWAP60 - price to beat. The price to beat is fixed inside a market, so the gap trend is the price trend: a least-squares slope over the one-per-second TWAP60 ticks of the last AT_GAP_TREND_LOOKBACK_SECONDS (default 5 s), shown as USD per lookback (gap_trend). A move against the side (UP: gap falling, DOWN: gap rising) is projected: favourable gap - (adverse rate x horizon), horizon = min(seconds left, 30 s). If the projected gap is below AT_MIN_GAP_USD (0 = below the price to beat) -> GAP_TREND_AGAINST. So a big cushion ignores a small adverse trend, a thin cushion near the end blocks on a slight one, and a flat or favourable trend never blocks. AT_GAP_TREND_MIN_MOVE_USD (default 0) ignores adverse moves up to that size as noise. Fewer than two ticks in the lookback, ticks (first to last) covering less than half of it, or no gap -> NO_BTC_DATA. It is a condition veto (only while the ask is in the buy band, then the calm wait applies). gap_trend is in the decision metrics and the feature log.

## Reasons
AUTOTRADE_STOPPED, KILL_SWITCH, BUY_GUARD_OFF, DAILY_LIMIT, STALE_BOOK, OUTSIDE_WINDOW, SLOT_BUSY, ASK_BELOW_MIN, ASK_ABOVE_MAX, CRASH_GUARD, FLIP_GUARD, CHOP_GUARD, JUMP_GUARD, SPREAD_TOO_WIDE, Z_TOO_LOW, VOL_SPIKE, NO_BTC_DATA, WAITING_CALM, NO_HISTORY, BOTH_SIDES_QUALIFY, GAP_TOO_SMALL, GAP_TREND_AGAINST, MAX_ENTRIES, OK_BUY. Record only when the reason changes.

## Settings (runtime-editable + .env.example; validated server and client)
AT_WINDOW_SECONDS=100, AT_MIN_SECONDS_LEFT=0, AT_ENTRY_MIN_ASK=0.90, AT_REENTRY_MIN_ASK=0.87, AT_MAX_ASK=0.94, AT_SELL_PRICE=0.98, AT_TRADE_AMOUNT_USDC=1, AT_STOP_LOSS_PCT=15, AT_MAX_ENTRIES_PER_MARKET=0, AT_MAX_DAILY_LOSS=2, AT_DAILY_PROFIT_TARGET=5, AT_MIN_GAP_USD=30, AT_MIN_HISTORY_SECONDS=2, AT_GAP_TREND_GUARD_ENABLED=true, AT_GAP_TREND_LOOKBACK_SECONDS=5, AT_GAP_TREND_MIN_MOVE_USD=2,
AT_CRASH_GUARD_ENABLED=true, AT_CRASH_LOOKBACK_SECONDS=5, AT_CRASH_DROP=0.10, AT_CRASH_COOLDOWN_SECONDS=10,
AT_FLIP_GUARD_ENABLED=true, AT_FLIP_LOOKBACK_SECONDS=30, AT_FLIP_OTHER_SIDE_MIN=0.80, AT_FLIP_COOLDOWN_SECONDS=15,
AT_CHOP_GUARD_ENABLED=true, AT_CHOP_WINDOW_SECONDS=10, AT_CHOP_MIN_MOVE=0.02, AT_CHOP_MAX_SWINGS=3, AT_CHOP_MIN_PATH=0.08, AT_CHOP_MAX_ER=0.25, AT_CALM_SECONDS=3, AT_CALM_RANGE=0.02,
AT_MAX_SPREAD=0.05, AT_MIN_Z=0.4, AT_VOL_SHORT_SECONDS=20, AT_VOL_LONG_SECONDS=120, AT_VOL_SPIKE_RATIO=2.0,
AT_JUMP_GUARD_ENABLED=true, AT_JUMP_LOOKBACK_SECONDS=3, AT_JUMP_MIN_MOVE=0.05, AT_JUMP_Z=6, AT_FEATURE_LOG_FILE=data/autotrade_features.csv
Validation: both min asks < AT_MAX_ASK < AT_SELL_PRICE <= 0.99.

## API
GET /api/autotrade/state (running, window, per-side ask/bid, seconds left, slot, cycle, position, last decision, guards + blocked_until), PATCH settings, POST start, stop, sell-all, GET trades (history, today/all-time stats), GET decisions. Same auth. Compact `autotrade` object in the WebSocket push.

## UI (web, desktop, Android)
New "Auto Trade" page with own nav button (do not remove existing items). Own Start/Stop (confirm on Start only), status chip (STOPPED / WAITING FOR WINDOW / ARMED / IN POSITION / BLOCKED: reason / STOPPED - 1 POSITION STILL OPEN), PAPER/LIVE badge, live panel (countdown, window progress, UP/DOWN ask/bid, band, next min ask, cycle), position card with Sell, guard panel (values, OK/BLOCKED + seconds), decision feed (~50), grouped settings form with Reset, trade history + stats. Build web assets the repo's way; never hand-edit backend/app/static.

## Required tests
1 window/band edges (120s no; 100s 0.90 yes; 0.899 no; 0.94 yes; 0.941, 0.95 no). 2 SLOT_BUSY. 3 sell -> re-entry; 0.87 yes, 0.869/0.86 no, every re-entry. 4 crash 0.95->0.90/0.88/0.80 in 3 s blocked, over 60 s allowed, re-allowed after cooldown+calm. 5 flip 15 s ago blocked, 40 s allowed. 6 zig-zag chop blocked, stable 3 s buys. 7 both sides / stale / kill / guard off / stopped -> no buy. 8 nothing after expiry. 9 NO_HISTORY for 5 s after restart. 10 autotrade excluded from limits and sell-alls. 11 API contract, settings validation, migration up/down. 12 independence of the two Start/Stops. 13 Android parsing, ViewModel, validation. 14 ER drift not chop; up-and-back is chop; flat ok; spread 0.06 no / 0.05 yes; z low/high; sigma ratio 2.5 spike; no BTC; jump 0.04 in 2 s; layers switch off; CSV + report script.

## Milestones
M0 recon+docs, M1 config, M2 pure engine+tests, M3 bot integration, M3b feature log+report, M4 API/WS/analytics, M5 web, M6 desktop, M7 Android, M8 docs, M9 regression + PR ready (owner merges).

## Decisions
- Stop keeps managing an open position (owner can change).
- Re-entry min is 0.87 for all re-entries (owner confirmed).
- Flip block lasts max(flip lookback, flip cooldown) after the other side's last ask >= 0.80 (the conservative reading; default 30 s).
- Calm-wait (G5): crash/flip/chop/jump/vol-spike vetoes are always remembered; spread/z/gap/gap-trend/no-data vetoes only while the ask is in the buy band, so a low price earlier does not delay a normal entry.
- "Both sides qualify" means both asks are in the band.
- Vol ratio uses strategy/hint.sigma_per_sqrt_s with a 2 s lag and 8 pairs (new optional min_pairs argument, default unchanged); z uses the hint's default sigma.
- AT_FEATURE_LOG_FILE is .env only (never writable from the API).

- Position tag is `auto` (positions.tag is String(8), "autotrade" does not fit); stage number 8. No migration needed.
- Cycle / entry counters are in memory: after a restart mid-market the next entry uses the stricter first-entry min ask.
- A rejected buy is not an entry.
- Android: the bottom bar gets a sixth item (label "Auto", the page title says Auto Trade) instead of an overflow, so no existing tab moves; an amber dot shows while an Auto Trade position is open. The top bar keeps the main engine controls and kill switch on every tab; the Auto Trade page has its own Start/Stop under the header and says so. The page polls `/api/autotrade/*` every second while visible (the WebSocket `autotrade` object only drives the tab dot).

Added by the full PR review (2026-12-15):
- The buy-guard breaker is judged while either system runs.
- The global MAX_DAILY_LOSS stop also blocks Auto Trade buys when the STAGE trades have hit it. Auto Trade's own losses count only toward AT_MAX_DAILY_LOSS (default 2 USDC since 2026-12-19, owner request; AT_DAILY_PROFIT_TARGET default 5 USDC, 0 = off; 0 = no cap of its own; realized PnL only, so the last trade can overshoot it).
- An Auto Trade buy is not sent if the ask has already fallen below the entry minimum.
- The main dashboard's open positions leave Auto Trade out (its page shows them); order history labels its orders Auto.
- Owner, 2026-12-15: stop-loss ON at 15% below the buy price (was 30%, and off before that).
- Owner, 2026-12-15: min history 2 s; crash guard 0.10 within 5 s; jump minimum 0.05 within 3 s. This replaces the spec examples: a slower fall under 0.10 (for example 0.95 -> 0.88 over 5 s) is no longer a crash.
- Owner, 2026-12-15: two phases by seconds_left. Early = above AT_EARLY_SECONDS (50) up to the window (100): buy band 0.87-0.93 for every entry, sell at 0.96. Late = 50 s and below: as before (0.90 first / 0.87 re-entry to 0.94, sell 0.98). The phase of the CURRENT time picks the band, the buy limit, the sell price and the take-profit floor, so an early position that is still open at 50 s is sold at 0.98 from then on. AT_EARLY_SECONDS=0 switches the early phase off. The settings form in web/desktop/Android does not show the AT_EARLY_* fields yet (API and .env only).

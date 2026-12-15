<p align="center">
  <img src="docs/banner.svg" alt="Polybot - Polymarket BTC 5m bot" width="720">
</p>

<p align="center">
  <a href="https://github.com/mainnetwallet/Polybot-BTC-5m/releases/latest"><img alt="latest APK release" src="https://img.shields.io/github/v/release/mainnetwallet/Polybot-BTC-5m?display_name=tag&label=release&color=2563eb"></a>
  <a href="https://github.com/mainnetwallet/Polybot-BTC-5m/actions/workflows/android-apk.yml"><img alt="Android build" src="https://img.shields.io/github/actions/workflow/status/mainnetwallet/Polybot-BTC-5m/android-apk.yml?branch=main&label=android%20build"></a>
  <img alt="mode" src="https://img.shields.io/badge/mode-paper%20by%20default-22c55e">
</p>

<p align="center">
  <img alt="Python 3.11+" src="https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white">
  <img alt="FastAPI" src="https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white">
  <img alt="React" src="https://img.shields.io/badge/React-20232A?logo=react&logoColor=61DAFB">
  <img alt="Kotlin" src="https://img.shields.io/badge/Kotlin-7F52FF?logo=kotlin&logoColor=white">
  <img alt="Jetpack Compose" src="https://img.shields.io/badge/Jetpack%20Compose-4285F4?logo=jetpackcompose&logoColor=white">
</p>

<p align="center">
  <a href="#quick-start-powershell">Quick start</a> ·
  <a href="android/README.md">Android app</a> ·
  <a href="#android-app-and-remote-access">Remote access</a> ·
  <a href="#linux-server-vps">Linux server</a> ·
  <a href="#how-it-works">How it works</a>
</p>

<p align="center">
  <img src="docs/safe-by-default.svg" alt="Safe by default: paper trading first, live trading is gated" width="460">
</p>

Local Windows app (or [Linux server](#linux-server-vps)) for Polymarket BTC up/down 5-minute markets: Python (FastAPI) backend, React dashboard and a native Android app (`android/`). **Paper trading is the default**; live trading is disabled until you pass explicit safety gates.

## Requirements

Windows 10/11, Python 3.11+, Node.js 20.19+ or 22.12+, Git, a synced system clock (clock drift makes books look stale), internet access to Polymarket.

## Quick start (PowerShell)

```powershell
git clone https://github.com/mainnetwallet/Polybot-BTC-5m.git
cd Polybot-BTC-5m
.\setup.bat      # once: venv, packages, .env from .env.example, data\ and logs\
.\start.bat      # start API + dashboard, opens the browser
.\stop.bat       # stop everything
```

Update and set up:

```powershell
cd .\Polybot-BTC-5m
git pull
.\setup.bat
```

Update and start:

```powershell
cd .\Polybot-BTC-5m
git pull
.\start.bat
```

Create `.env` (only if setup did not create it) and edit it:

```powershell
Copy-Item .env.example .env
notepad .env
```

- Dashboard `http://127.0.0.1:5173`, API `http://127.0.0.1:8000`, docs `/docs`.
- `start.bat` runs setup itself if `.venv`, `frontend\node_modules` or `.env` is missing, and **restarts** a running copy (`-NoRestart` keeps it, `-NoBrowser` skips the browser, `-Detach` returns the prompt).
- The bot always starts **STOPPED**; start it from the dashboard. Orders, positions and settings persist in `data\polymarket_bot.db`.
- `stop.bat` stops the bot through the API using `API_TOKEN` (or the admin login) from `.env`, then ends the processes.
- Update: `.\stop.bat`, `git pull`, `.\setup.bat`, `.\start.bat`.
- Clean reinstall: `.\stop.bat; Remove-Item -Recurse -Force .venv, frontend\node_modules; .\setup.bat` (keeps `.env` and the database).
- Private repo: sign in via Git Credential Manager; never put a token in the clone URL.

## Strategy

All values are defaults and can be changed in Settings or `.env`. Up to 4 buys per market (one per stage 0-3); every stage buys and sells only its own shares.

| Stage | Entry | Take-profit | Stop-loss |
| --- | --- | --- | --- |
| **0** early buy | `180`-`100`s left, ask `0.70`-`0.96` (cheaper buys up to `0.85`; `0.89`+ only after 50% of the window), BTC gap >= `$80` beyond the price to beat (`$70` for the `0.89`+ buys). One buy per market | Best bid `+10%` / `+7%` / `+5%` over avg cost (buy below `0.80` / `0.80`-`0.85` / `0.85`+), at most bid `0.98` (`STAGE0_SELL_CAP_PRICE`, editable in Settings); `0` = hold | `60%` below avg cost (`30%` if bought at `0.89`+) |
| **1** stage 1 | `90`-`50`s left (until stage 2 starts), best ask >= `0.85`, gap >= `$45` (waits and buys as soon as it gets there inside that window) | Bought up to `0.88`: `+8%`; dearer: bid `0.98` | `18%` |
| **2** add-on | `<= 50`s left, ask `0.88`-`0.97`, spread <= `0.05`, gap >= `$38` | Bid `0.98` | `10%` |
| **3** add-on | `<= 30`s left, ask `0.90`-`0.98`, spread <= `0.05`, bid above the current stop by `0.01`, gap >= `$35` | held to settlement | `5%`, tightening to `3%` with <= 20s left and `2%` with <= 10s left |

- Entries are marketable BUY (FOK) at the current ask; exits (take-profit / stop-loss) are marketable SELL (FAK: whatever fills above the floor is sold, the remainder is retried). A take-profit floor sits `SELL_FLOOR_TOLERANCE_TICKS` ticks (default 1, 0.01 each) under the take-profit price. `0.85` / `0.88` / `0.90` are triggers, never limit prices; `MAX_EXECUTION_PRICE` caps the price paid.
- Take-profit sells are marketable and never below their sell price minus the floor tolerance. Stop-loss sells at market with no floor. `0` turns a stop-loss off.
- A blocked or failed entry is retried on the next book event and every 0.5s while the book is quiet.
- A partly filled paper buy is topped up only while its entry rules still hold (own time window, ask threshold, BTC gap, no kill switch / daily limit). Live FOK buys fill completely or not at all.
- A failed take-profit sell is retried every 10ms for a ~22 s window (2200 attempts at the default gap), then left to settlement. A failed stop-loss sell is never given up: after that window it keeps retrying once per second. Attempts refused by a 429 rate limit do not use up the budget.
- Execution is WebSocket/event-driven, no sleeps in the trigger path.

## Dashboard

**Overview** market, countdown, UP/DOWN asks, feed health · **Strategy** live evaluation and trigger audit trail · **Trading** orders, positions, quick sell · **Analytics** PnL, win rate, fees · **Settings** runtime values, live readiness, resets · **Logs** live log stream.

## Configuration

`.env` is created by setup, read only at startup (restart after editing), git-ignored and must never be shared. Write `KEY=value` without quotes or spaces. **Every key is documented in [`.env.example`](.env.example).** Paper mode needs no edits.

Most used keys:

| Key | Default | Meaning |
| --- | --- | --- |
| `STAGE1_THRESHOLD` / `STAGE1_SECONDS` | `0.85` / `90` | Stage 1 ask trigger and window |
| `STAGE0..3_ENABLED` | `true` | Switch a stage fully on/off |
| `STAGE0_*`, `STAGE1_*`, `STAGE2_*`, `STAGE3_*` | see table above | Timing, ask range, take-profit, stop-loss per stage |
| `MIN_PRICE_GAP_USD` / `STAGE2_...` / `STAGE3_...` | `45` / `38` / `35` | BTC (Chainlink TWAP60) must be this far beyond the price to beat; `0` = off; missing BTC data blocks the buy |
| `TRADE_AMOUNT_USDC` | `2` | Notional per trade |
| `MAX_EXECUTION_PRICE` | `0.98` | Hard price cap for every stage, stage 0 included (stage 0 also needs `STAGE0_MIN_ASK` at or below it) |
| `STAGE1_MAX_ASK` | `0.97` | Stage 1 does not buy when the best ask is above this |
| `STAGE2_MAX_ASK` | `0.97` | Stage 2 does not buy when the best ask is above this (buys at 0.97, never at 0.98+); `STAGE2_SELL_PRICE` must be >= this + 0.01 |
| `STAGE2_MAX_SPREAD` | `0.05` | Stage 2 does not buy when best ask - best bid is wider than this (`0` = off) |
| `STAGE3_MAX_ASK` | `0.98` | Stage 3 does not buy when the best ask is above this (buys up to and including 0.98) |
| `STAGE3_MAX_SPREAD` | `0.05` | Stage 3 does not buy when best ask - best bid is wider than this (`0` = off) |
| `STAGE3_MIN_STOP_HEADROOM` | `0.01` | Stage 3 buys only if the best bid is at least this far above the stop-loss level that applies right now (`0` = off) |
| `STAGE0_BLOCK_ASK` | `0.98` | Same for stage 0 (stage 0 keeps 0.98) |
| `STAGE1..3_BLOCK_ASK` | `0.99` | Once either side's best ask reaches this inside that stage's window, the stage stops buying in that market (even if the ask falls back). Per market and per stage; resets on restart |
| `STALE_DATA_MAX_AGE_MS` | `2000` | Max book age for a buy (exits skip the check) |
| `MAX_DAILY_LOSS` / `DAILY_PROFIT_TARGET` / `MAX_TRADES_PER_DAY` | `2.0` / `4.0` / `600` | Risk limits |
| `MAX_OPEN_POSITIONS` | `1` | Per-market position cap |
| `DUPLICATE_POLICY` | `one_per_market` | or `one_per_side`, `allow` |
| `CONFLICT_POLICY` | `up_first` | or `down_first`, `highest_ask`, `block_both` |
| `PAPER_STARTING_BALANCE` / `PAPER_FILL_RATIO` / `PAPER_SLIPPAGE_BPS` / `PAPER_FEE_RATE` | `100.0` / `1.0` / `0` / `0.07` | Paper simulation |
| `API_TOKEN`, `ADMIN_USERNAME`, `ADMIN_PASSWORD` | empty / `admin` / empty | API secret and dashboard login (empty password = login disabled) |

Settings page overrides (stored in SQLite): trigger, stage 1, max price, trade amount, daily loss/target, stale age, duplicate/conflict policy, paper slippage/fee, trades per day, open positions. Secrets and live switches are environment-only.

## One-tap buy

A manual buy button next to the BTC tape chart (dashboard) and under the odds (Android app). Each side (Up / Down) has three dollar buttons (default $1, $2, $5; change them with **Edit**, saved in the browser / on the phone; limits $1 to `TAP_BUY_MAX_USDC`, default $100).

- **One tap = one market buy.** No confirm step. A second tap within 1 s is ignored (client and server), a tap is refused while another is in flight, and every tap carries a request id so a retried request never buys twice.
- **Separate from the strategy.** One-tap shares are their own position row, tagged **One-tap** (cyan). No take profit, no stop loss: they are held until the market settles or you sell them by hand. They never count towards max open positions, daily loss/profit or trades per day, and are never topped up.
- **40¢ floor.** A side whose best ask is under 40¢ (for example a DOWN at 1¢ in a market that already went UP) cannot be bought with a tap: its buttons are greyed out on the dashboard and in the app ("Down under 40¢: buy is off"), and the server refuses the buy too (`ask_too_low`), so even a stale screen cannot buy it. Exactly 40¢ and above is allowed. The server default is `TAP_MIN_ASK` in `backend/app/order_manager/manager.py` (sent to the clients as `tap.min_ask`); the owner can change the minimum in the One-tap settings, and the client then sends its own `min_ask` with the buy (`0` switches the floor off), which the server applies.
- **Selling.** Each one-tap row has its own Sell button. **Sell all** sells the strategy stages only; **Sell all tap** sells the one-tap shares only.
- **Direction hint.** A line above the buy rows (web dashboard, desktop window and the Android app) shows which way the round leans, e.g. `Lean UP 72% · gap +$38 · edge +4¢`. `P(UP) = Φ(gap / (σ × √seconds_left))`, with gap = BTC price minus the price to beat and σ from the last 10 minutes of the TWAP60 series (`backend/app/strategy/hint.py`; σ is corrected for the smoothing of the 60 s TWAP, and a probability never goes above 97%). Edge = win chance − ask − taker fee (the same fee formula as the engines), **before slippage**, so a small edge is no edge. The line always names the side it expects to win (`Strong` from 85%, `Lean` from 65%, `Slight` below that) and shows the edge of that same side; it never switches sides. The two asks add up to about 100¢, so the expected winner is often the expensive one, and the other side can look cheap compared with the hint: the web and desktop tooltip says so, but that is a price difference, not a call that it wins. It is a hint only: it never blocks or triggers a buy, and it is hidden on a backend that does not send one.
  - **Is it any good?** The bot logs the hint once per round at 120/60/30/15 s left to `data/hint_checkpoints.csv` (`HINT_LOG_FILE`, empty = off). After a few hundred rounds run `python scripts/hint_calibration.py`: it joins the log with the real outcomes and prints calibration (when it said 80%, how often did that side win?), the Brier score and the average result per share of buying the best side after fees. Judge the hint by that, not by how it looks; 5-minute BTC is close to a coin flip.
- **Needs the bot RUNNING.** The kill switch, a stale or missing order book and the balance check still apply. It ignores the buy-guard switch because it is a manual buy.
- API: `POST /api/orders/tap-buy` (`market_id`, `side`, `amount`, optional `request_id`).

## Auto Trade

A separate auto-trading system for the last seconds of each 5-minute market. It has its **own page, own Start / Stop, own settings and own positions** (web dashboard, desktop window and Android app) and does not change stages 0-3, one-tap buy, Telegram or analytics numbers. Full rules: [docs/autotrade/SPEC.md](docs/autotrade/SPEC.md). Prices are USDC per share (`0.90` = 90 cents).

- **Entry.** In the last `AT_WINDOW_SECONDS` (100) it buys the moment a side's best ask is inside `[min, AT_MAX_ASK]`: min is `AT_ENTRY_MIN_ASK` (0.90) for the first buy of a market and `AT_REENTRY_MIN_ASK` (0.87) for every re-entry; above `AT_MAX_ASK` (0.94, inclusive) it never buys. Size is `AT_TRADE_AMOUNT_USDC` (2). If both sides qualify at once it buys neither.
- **Exit.** Sells when the best bid reaches `AT_SELL_PRICE` (0.98) with the same retry behaviour as the take-profit sells; otherwise the shares are held to settlement. A stop-loss sells at the market when the bid is `AT_STOP_LOSS_PCT` (default 15, 0 = off) percent below the average buy price. The fill can be lower than that level when the price falls fast.
- **One position at a time.** One open or in-flight position per market; after it is fully sold the bot may buy again if the rules match (unlimited unless `AT_MAX_ENTRIES_PER_MARKET` is set). No top-up of partial fills.
- **Guards (any one can veto a buy, each can be switched off).** Crash (a side fell 0.05 within 10 s), flip (the other side was at 0.80+ within 30 s), jump (a drop that is large against recent noise), chop (zig-zag price: efficiency ratio and swing count), spread, and BTC confirmation (z-score of the Chainlink gap against volatility, plus a volatility-spike check). After a veto it waits for `AT_CALM_SECONDS` of calm price before buying; with less than `AT_MIN_HISTORY_SECONDS` of history it does not buy. Every skip is recorded with a plain-words reason (the decision feed on the page).
- **Independent Start / Stop.** Auto Trade is STOPPED after every backend restart and works while the main bot is stopped (and the main bot works while Auto Trade is stopped). Stop means "no new buys": an open Auto Trade position is still sold at the target or settled, and the page shows `STOPPED - 1 position still open` with a Sell button. The kill switch, buy-guard breaker, stale-book check, balance check and daily-loss halts still apply to its buys. The mode cannot be switched while Auto Trade runs.
- **Isolation.** Its orders and positions carry their own tag (`auto`, stage 8). They do not count toward `MAX_OPEN_POSITIONS`, the duplicate/conflict policies, the stage stop-loss logic, "Sell all" or "Sell all tap"; the page has its own Sell button (`POST /api/autotrade/sell-all`).
- **Settings.** Every number is an `AT_*` setting (see `.env.example`), editable on the Auto Trade page and saved like the other runtime settings (`Reset to defaults` restores the `.env` values).
- **API** (same token as the rest): `GET /api/autotrade/state`, `GET|PATCH /api/autotrade/settings`, `POST /api/autotrade/settings/reset`, `POST /api/autotrade/start` (`confirm_live` and `confirmation_phrase` in live mode), `POST /api/autotrade/stop`, `POST /api/autotrade/sell-all`, `GET /api/autotrade/trades`, `GET /api/autotrade/decisions`. A compact `autotrade` object is also part of the WebSocket state push and `GET /api/state`, and `GET /api/analytics` has an additive `autotrade` breakdown.
- **Paper first.** Run it in paper mode for a few hundred rounds and tune from the report below before any small live size.

## Tuning Auto Trade filters

While Auto Trade is running it writes `data/autotrade_features.csv` (`AT_FEATURE_LOG_FILE`, empty = off). The guard numbers are starting guesses, so collect a few hundred rounds in paper mode, then run from the repo root:

```bash
.venv/bin/python scripts/autotrade_filter_report.py      # Windows: .venv\Scripts\python.exe scripts\autotrade_filter_report.py
```

It compares buying with no filters, each filter alone and all filters as they ran (trades, win rate, PnL), and counts the losers and winners each filter would have blocked. Paper results are usually better than live ones.

## Buy guards and Telegram

Two volatility circuit breakers switch **all new buys off** (every stage). The bot keeps running: take-profit,
stop-loss, settlement and market data are not affected, so open positions are still managed.

| Guard | Trips when | Setting (.env / dashboard) |
| --- | --- | --- |
| BTC gap | BTC is `BUY_GUARD_GAP_USD` (default 500) or more above **or** below the current window's price to beat | `BUY_GUARD_GAP_USD`, 0 = off |
| BTC trend | BTC moved `BUY_GUARD_TREND_USD` (default 1000) or more up **or** down over the last `BUY_GUARD_TREND_MARKETS` (default 3) windows, current one included | `BUY_GUARD_TREND_USD`, `BUY_GUARD_TREND_MARKETS` |

Both use the official Chainlink TWAP60 series the markets settle on. The trend guard needs real BTC history that
reaches back that far (kept in `data/btc_ticks.csv`); until it has it, it waits instead of guessing.

When a guard trips, Telegram gets an alert with the reason and buying goes off. What happens next:

* **Do nothing: buying comes back by itself after 1 hour** (`BUY_GUARD_RESUME_MINUTES=60`). The wait is counted from
  the trip. When it ends, every guard is reset to zero (a guard you had switched on over earlier is armed again),
  buying is on, and Telegram says so. If BTC is still 500 USD (or more) above/below the price to beat, the gap guard
  trips again at once: you get a new Telegram alert and a new 1-hour wait.
* **Change the wait any time** from any of the three places: send `Delay 30` / `Delay 90m` / `Delay 2h` to the Telegram
  bot (`Delay off` = never switch back on by itself, plain `Delay` shows the current wait), edit *Buy guard:
  auto-resume after* in the dashboard Settings page, or the same field in the Android app's Settings. It also
  applies to a countdown that is already running (0 = no auto-resume, max 24 h).
* **Turn buying on now**: send `Buy` to the Telegram bot, press **Buy ON** in the web dashboard top bar, or the
  **BUY** button in the Android app. If BTC is still past the limit when you do, that guard stays quiet until BTC is
  back inside its limit, then re-arms.
* **Permanent off**: send `Off` (or `Stop`, `Permanent`) to Telegram, press **Buy OFF** in the dashboard / app, or
  **Off today** while a guard has buying off. This cancels the 1-hour timer: buying stays off for the rest of the
  day and switches itself back on at the start of the next day (00:00 UTC, the same day boundary as the daily loss
  limit), with the guards re-armed. `Buy` turns it on earlier.

`Status` on Telegram shows the BTC gap / trend now and when buying comes back. The switch and its start time are
saved, so a restart does not silently turn buying back on early or lose the countdown.

**Telegram layout.** Every alert and reply has the same shape: a one-line bold headline, a small aligned table with
the numbers, one or two plain sentences, and tap buttons under it (**Buy on**, **Off for today**, **Status**,
**Auto-resume** with 15 min / 30 min / 1 h / 2 h / never presets). Typed commands still work exactly as before. The
"/" menu lists `/status`, `/buy`, `/off`, `/delay`, `/help`; `/start` (and `/help`) shows the status panel and the
command list, puts a permanent button bar (Buy · Off · Status · Delay) under the chat, and never changes the buy switch. The layout lives in `backend/app/services/telegram_format.py`.

Telegram setup: create a bot with @BotFather, set `TELEGRAM_BOT_TOKEN`, send the bot one message, open
`https://api.telegram.org/bot<TOKEN>/getUpdates`, and put `chat.id` into `TELEGRAM_CHAT_ID`. Only that chat can
send commands or tap buttons (`Buy`, `Off`, `Delay <minutes>`, `Status`, `Help`); commands sent while the backend was down are ignored.
API: `POST /api/buys {"enabled": true|false}` (`false` = off for the rest of the day); the wait is the
`buy_guard_resume_minutes` setting (`PATCH /api/settings`).

## Live trading

Off by default, never enabled automatically. All of these are required:

1. `LIVE_TRADING_ENABLED=true` and `POLYMARKET_GEO_VERIFIED=true` (only after confirming your jurisdiction is eligible)
2. `POLYMARKET_PRIVATE_KEY` and `POLYMARKET_FUNDER_ADDRESS` with funded **pUSD** (API-only wallets must wrap USDC.e via the Collateral Onramp) and a positive CLOB allowance
3. Bot stopped with no outstanding orders, mode switched in the dashboard, confirmation phrase `GO LIVE`

`POLYMARKET_SIGNATURE_TYPE`: `0` EOA, `1` email/Magic proxy, `2` browser (MetaMask) proxy, `3` smart-contract wallet. For types 1-3 the funder is the **proxy wallet address from your Polymarket profile**, not your MetaMask address. Unsure which type? Run `.venv\Scripts\python.exe scripts\check_wallet.py` (read-only, shows the pUSD balance per type).

Winning tokens become pUSD only after redemption: claim on polymarket.com, or set `LIVE_AUTO_REDEEM=true` and `pip install -r backend/requirements-redeem.txt` (optional Relayer key for gasless redeem). Keys are read from the environment only and never sent to the browser. The kill switch blocks new orders and stops the bot; it cannot undo fills.

**Stopping the bot does not protect open positions.** While the bot is stopped (or the kill switch is on) take-profit and stop-loss do not run and manual *Sell* is refused. Before you press Stop, sell or accept the open live positions; they otherwise settle at market end.

Paper mode uses live market data, simulates fills against the ask ladder and keeps its balance and stats separate from live. Settlement: a position shows *settling...* until the winner is known (CLOB, Gamma, wallet `redeemable`); a WARNING in Logs appears after 3 minutes.

## Android app and remote access

`android/` is a native Kotlin/Compose client for the same REST API and WebSocket (no trading logic of its own). Build, install and APK releases: [android/README.md](android/README.md).

Away from home the PC publishes a free Cloudflare quick tunnel and writes its changing URL into a secret GitHub Gist that the app reads:

1. In `.env` set a long random `API_TOKEN` (32+ chars), keep `HOST=127.0.0.1`, change `ADMIN_PASSWORD`.
2. Create a classic GitHub token with **only** the `gist` scope and set `GIST_TOKEN=...`.
3. Add `QUICK_TUNNEL=1`, run `start.bat` (installs `cloudflared` via winget if missing, prints `In the app enter: gist:<id>`).
4. In the app enter `gist:<id>` and the `API_TOKEN`, tap *Test connection*, then *Save*. After a PC restart the app re-reads the Gist and reconnects itself.

Every endpoint except `/healthz` and `/api/health` needs `API_TOKEN`; treat it and `GIST_TOKEN` like passwords.

## Linux server (VPS)

The same bot runs on a Linux server with the same one-command workflow as `start.bat`. It needs `git`, Python 3.11+ with `venv`, Node.js 20.19+ or 22.12+ and a synced clock.

```bash
git clone https://github.com/mainnetwallet/Polybot-BTC-5m.git
cd Polybot-BTC-5m
./setup.sh       # once: .venv, packages, .env from .env.example, data/ and logs/, database
./start.sh       # every time: git pull + restart API and dashboard
```

`./setup.sh` is optional: `./start.sh` runs it by itself when `.venv`, `frontend/node_modules` or `.env` is missing. After that `./start.sh` is the only command you need, also for every update. It stops the running copy, runs `git pull`, installs packages only when `requirements.txt` / `package-lock.json` changed, then starts the API and the dashboard in the background and gives the prompt back.

```bash
nano .env        # settings are read only at startup: edit, then ./start.sh again
./stop.sh        # stop everything
```

- Dashboard: `http://SERVER_IP:5173` (open port 5173 in the server firewall). The API stays on `127.0.0.1:8000`; the dashboard proxies `/api` to it.
- Set `ADMIN_PASSWORD` (and a long `API_TOKEN`) in `.env` first. Without `ADMIN_PASSWORD` the dashboard listens on `127.0.0.1` only; reach it with `ssh -L 5173:127.0.0.1:5173 USER@SERVER` and open `http://127.0.0.1:5173`.
- Options: `--attach` stays in the terminal (Ctrl+C stops everything), `--no-pull` skips `git pull`, `--no-restart` keeps a running instance, `--local` keeps the dashboard on `127.0.0.1`.
- The bot starts **STOPPED** after every start: press Start in the dashboard. Orders, positions and settings persist in `data/polymarket_bot.db`.
- Logs: `logs/backend.log`, `logs/backend.err.log`, `logs/frontend.err.log`.
- Android app: same steps as [Android app and remote access](#android-app-and-remote-access). Put `API_TOKEN`, `ADMIN_PASSWORD`, `GIST_TOKEN` (classic token, only the `gist` scope) and `QUICK_TUNNEL=1` in `.env`, then `./start.sh`: it downloads `cloudflared` into `.bin/` by itself, starts the tunnel, writes the link into your secret Gist and prints `In the app enter: gist:<id>`. The tunnel needs no open firewall port. Enter that `gist:<id>` and the `API_TOKEN` in the app.
- Same `.env` keys as on Windows, see [Configuration](#configuration).
- If `git pull` fails (local changes, no network) the script says so and starts the version that is already there. Private repo: use an SSH deploy key or a credential helper, never a token in the clone URL.

## How it works

```text
Gamma API (market discovery) -> active BTC up/down market
  -> CLOB WebSocket (book, price_change, best_bid_ask)
  -> strategy engine -> execution guards (fresh data, price cap, risk, duplicate/conflict, expiry)
  -> paper engine (simulated) or live engine (CLOB FOK buys / FAK sells)
  -> SQLite + analytics -> WebSocket push (every book event) -> dashboard / Android app
```

Orders are never sent after market expiry; duplicates are blocked by per-market locks and an idempotency key. Backend modules (`backend/`): `market_discovery`, `market_data`, `strategy`, `risk_manager`, `order_manager`, `paper_trading`, `live_trading`, `portfolio`, `monitoring`, `services.bot`, `api`.

## Data, logs and resets

- `data\polymarket_bot.db` (SQLite) · `logs\backend.log` (rotating) · `logs\*.out.log` / `*.err.log` (uvicorn, vite) · `logs\pids\`
- **Settings > Danger zone:** *Reset paper account* (bot stopped; live data untouched), *Reset daily trades & PnL* (any time, lifts daily halts), *Full server reset* (wipes the database, back to paper/`.env` defaults, type `RESET ALL`, refused while live positions are open).

## Testing

```bat
cd backend && ..\.venv\Scripts\python.exe -m pytest -q
cd frontend && npm run build
```

## Limitations

- Live execution was never exercised with real funds; `POLYMARKET_GEO_VERIFIED` is `true` in `.env.example` (set it to `false` if you are not sure Polymarket is allowed where you live); the code default is `false`.
- Paper fees are approximate; on-chain reconciliation is best-effort (CLOB responses only).
- Gamma can keep a market `closed:false` for a while after expiry, so a paper position may stay open across a restart.
- Only one market family (`SERIES_SLUG`, default `btc-up-or-down-5m`).
- Fix clock sync instead of raising `STALE_DATA_MAX_AGE_MS`.

## Troubleshooting

- **`.\setup.bat` not recognized** - PowerShell needs the `.\` prefix. **`python`/`node`/`git` not found** - install, reopen PowerShell, rerun setup.
- **`.env` change ignored** - restart (`.\stop.bat`, `.\start.bat`). **Bot STOPPED after restart** - intended.
- **Port 8000/5173 in use** - close the other process or run `.\stop.bat`. **Startup failed** - read `logs\backend.err.log`, `logs\frontend.err.log`, `logs\backend.log`.
- **Bot does not trade** - check it is RUNNING, the market is in a stage window, the ask reaches the trigger, data is fresh, risk limits are intact, and the Strategy audit trail for blocks.
- **Paper reset does nothing** - stop the bot first. **Live options disabled** - intended, see Live trading.

## Risk warning

This software can place real orders if you enable live trading. Prediction markets are risky and you can lose your entire balance. Start in paper mode, verify your jurisdiction and credentials, use small sizes. Not financial advice.

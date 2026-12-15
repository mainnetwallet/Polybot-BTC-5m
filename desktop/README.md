# Polybot desktop: always-on-top one-tap + Auto Trade window

A small PC window with the same two cards as the phone app's Overview: the countdown / BTC / gap / account card
and the **One-tap buy** card. It stays above every other window (Chrome, games, fullscreen apps), so you can trade
while watching a chart. It talks to the same backend as the Android app (REST + `/api/ws`), so no trading logic changed.

## Run (Windows)

1. Start the bot as usual: `start.bat` in the repo root.
2. Double-click `desktop\start-desktop.bat` (the first run runs `npm install`, Node.js 20+ needed).

Because the app lives inside the repo it reads `API_TOKEN` and `PORT` from the repo's `.env` by itself.
For another address or token use the gear: **Bot connection**.

## Using it

- Tap **UP** or **DOWN** to select a side (tap again to clear); only that side's `$` buttons work. Nothing is selected at the start.
- **OFF / ON** switches one-tap buy (OFF at the start, so a stray click never buys).
- One click on a `$` button is one market buy, no confirm step. The buttons lock for a second after every tap.
  A side priced under your lowest share price (default 40 cents) stays off; the server refuses it too.
- Gear: buy amounts, lowest share price, bot address / token, always on top, window size (70 to 200 %).
- Pin icon (top right): always on top on/off. Drag the window by its top strip. The chevron folds the card.
- Position and settings are remembered (`%APPDATA%\polybot-desktop\config.json`).

## Auto Trade tab

The strip under the top card switches between **One-tap** and **Auto Trade** (the choice is remembered). The Auto Trade tab
talks to `/api/autotrade/*` and has its **own Start / Stop**, separate from the main bot:

- **START** needs a second click within 4 seconds (Stop never asks). In **LIVE** mode it also needs the live confirmation phrase.
- The chip shows STOPPED / WAITING FOR WINDOW / ARMED / IN POSITION / BLOCKED: reason / STOPPED, 1 POSITION OPEN.
- It shows the 100 s window progress, the buy band (current minimum ask to maximum ask), UP / DOWN ask and bid, the open position
  with live PnL and a **SELL** button, and the last decisions in plain words.
- Stop only stops new buys: an open position is still sold at the target or settled, or sold by hand with **SELL**.
- Settings and the guard panel (crash, flip, chop, BTC z-score) live on the web page and in the Android app.

## Without the bot (try the look)

```
npm run mock        # fake bot on http://127.0.0.1:8000  (MOCK_LIVE=1 = red LIVE look, MOCK_TOKEN=x = needs a token)
npm start
```

`node dev/selftest.js` checks the connection code (feed, tap-buy, Auto Trade start / stop / sell, wrong token) against the mock.
In the mock, `POST /mock/seek?s=60` puts the market 60 s from its end, which opens the Auto Trade window.

## Build one .exe

Double-click `build-exe.bat`: it makes `dist\Polybot-One-tap.exe`, one portable exe you can run anywhere.
Signing is switched off on purpose (no certificate, and it avoids the Windows "symbolic link privilege" error), so SmartScreen may warn: More info, Run anyway.

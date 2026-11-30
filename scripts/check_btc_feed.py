"""Live diagnostic for the Price To Beat / Current Price feed.

Run from the repo root:   .venv/bin/python scripts/check_btc_feed.py   (Windows: .venv\\Scripts\\python.exe scripts\\check_btc_feed.py)
Prints exactly what Polymarket answers so a blocked/changed endpoint is obvious:
  * Gamma eventMetadata.priceToBeat (the default Price To Beat source) for the current window
  * the first frames of every PolyBolt connection variant (Chainlink BTC/USD 60s TWAP, authenticated)
Compare the printed values with the Polymarket event page of the same window.
"""
from __future__ import annotations

import asyncio
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

import httpx  # noqa: E402

from app.config.settings import Settings  # noqa: E402
from app.market_data.btc_price import BROWSER_HEADERS, BtcPriceFeed  # noqa: E402


async def check_gamma(settings: Settings) -> None:
    now = int(time.time())
    start = now - now % 300
    slug = f"{settings.event_slug_prefix}-{start}"
    print(f"== gamma priceToBeat: {slug}")
    async with httpx.AsyncClient(timeout=8, headers=BROWSER_HEADERS, follow_redirects=True) as http:
        try:
            r = await http.get(f"{settings.gamma_base_url.rstrip('/')}/events", params={"slug": slug})
            data = r.json()
            event = data[0] if isinstance(data, list) and data else {}
            print(f"  HTTP {r.status_code}  eventMetadata: {json.dumps(event.get('eventMetadata'))}")
        except Exception as exc:
            print(f"  ERROR {type(exc).__name__}: {exc}")


async def check_ws(settings: Settings, mode: int, seconds: float = 10.0) -> None:
    feed = BtcPriceFeed(settings)
    print(f"== PolyBolt {settings.polybolt_ws_url} mode {mode} (origin={mode % 2 == 1})")
    try:
        creds = await feed._credentials()
        print("  credentials: ok")
        async with feed._connect(mode) as ws:
            await ws.send(feed._auth_frame(creds))
            await ws.send(feed._subscribe_frame(mode))
            end = time.monotonic() + seconds
            shown = 0
            while time.monotonic() < end:
                try:
                    raw = await asyncio.wait_for(ws.recv(), timeout=1.0)
                except (TimeoutError, asyncio.TimeoutError):
                    continue
                text = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else raw
                feed.handle_message(text)
                if shown < 3 and text.strip().upper() not in ("PING", "PONG"):
                    print("  frame:", text[:220])
                    shown += 1
            print(f"  ticks parsed: {feed._messages}  latest: {feed.latest}  last_error: {feed._last_error}")
    except Exception as exc:
        print(f"  ERROR {type(exc).__name__}: {exc}")


async def main() -> None:
    settings = Settings()
    await check_gamma(settings)
    for mode in range(2):
        await check_ws(settings, mode)


if __name__ == "__main__":
    asyncio.run(main())

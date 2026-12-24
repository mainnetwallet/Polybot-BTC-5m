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
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

import httpx  # noqa: E402

from app.config.settings import Settings  # noqa: E402
from app.market_data.btc_price import BROWSER_HEADERS, BtcPriceFeed  # noqa: E402
from app.market_discovery.types import MarketInfo  # noqa: E402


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


async def compare_price_to_beat(settings: Settings, windows: int = 6) -> None:
    """Website openPrice next to Gamma's priceToBeat for recent windows: the two should be equal."""
    now = int(time.time())
    feed = BtcPriceFeed(settings)
    print("== price to beat: website vs gamma")
    async with httpx.AsyncClient(timeout=8, headers=BROWSER_HEADERS, follow_redirects=True) as http:
        feed._http = http
        for back in range(windows):
            start = now - now % 300 - back * 300
            slug = f"{settings.event_slug_prefix}-{start}"
            began = datetime.fromtimestamp(start, timezone.utc).replace(tzinfo=None)
            market = MarketInfo(
                market_id=slug, slug=slug, event_slug=slug, series_id="", window_start=began,
                window_end=began + timedelta(seconds=300), up_token_id="", down_token_id="",
            )
            gamma = await feed._fetch_open_price_gamma(market)
            web = await feed._fetch_open_price_website(market)
            print(f"  {slug}  website={web[0] if web else None}  gamma={gamma[0] if gamma else None}")
            if web is None:
                print(f"    reason: {feed._beat_error}")


async def watch_live_price(settings: Settings, samples: int = 8) -> None:
    """Newest price-history point of the running window every 2 s, with its age."""
    start = int(time.time()) // 300 * 300
    began = datetime.fromtimestamp(start, timezone.utc)
    iso = "%Y-%m-%dT%H:%M:%SZ"
    params = {
        "symbol": "BTC", "eventStartTime": began.strftime(iso), "variant": "fiveminute",
        "endDate": (began + timedelta(seconds=300)).strftime(iso), "twapEnabled": "true", "twapLookbackSeconds": 60,
    }
    print("== live price (website price-history)")
    async with httpx.AsyncClient(timeout=8, headers=BROWSER_HEADERS, follow_redirects=True) as http:
        for _ in range(samples):
            try:
                r = await http.get(f"{settings.crypto_price_api_url.rsplit('/', 1)[0]}/price-history", params=params)
                last = max(r.json(), key=lambda row: row["timestamp"])
                age = time.time() - last["timestamp"] / 1000
                print(f"  {time.strftime('%H:%M:%S')}  HTTP {r.status_code}  price={last['value']}  age={age:.1f}s")
            except Exception as exc:
                print(f"  ERROR {type(exc).__name__}: {exc}")
            await asyncio.sleep(2)


async def check_ws(settings: Settings, mode: int, seconds: float = 10.0) -> None:
    feed = BtcPriceFeed(settings)
    print(f"== PolyBolt {settings.polybolt_ws_url} mode {mode} (origin={mode % 2 == 1})")
    try:
        creds = await feed._credentials()
        print("  credentials: ok")
        async with feed._connect(mode) as ws:
            await ws.send(feed._auth_frame(creds, settings.chainlink_api_key.strip()))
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
    await compare_price_to_beat(settings)
    await watch_live_price(settings)
    for mode in range(2):
        await check_ws(settings, mode)


if __name__ == "__main__":
    asyncio.run(main())

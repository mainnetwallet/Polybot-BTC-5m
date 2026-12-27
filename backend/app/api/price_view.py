"""A picture of Polymarket's own price row, taken by a headless browser on this machine. Display only.

Needs `pip install playwright` and `playwright install chromium`; without them the answer says so.
The browser starts when the app asks and closes after 30 idle seconds.
"""

from __future__ import annotations

import asyncio
import base64
import re
import time
from collections import deque

IDLE_SECONDS = 30
RETRY_SECONDS = 30
SHOT_EVERY = 0.4


class PriceView:
    def __init__(self) -> None:
        self._task: asyncio.Task | None = None
        self._asked = self._taken = 0.0
        self._failed = float("-inf")
        self._image = self._error = ""
        self._changed = 0.0
        self._messages: deque[float] = deque(maxlen=500)  # times of live-feed messages

    def read(self) -> dict:
        now = self._asked = time.monotonic()
        if (self._task is None or self._task.done()) and now - self._failed >= RETRY_SECONDS:
            self._image = self._error = ""
            self._task = asyncio.get_running_loop().create_task(self._run())
        fresh = bool(self._image) and now - self._taken < 10
        recent = sum(1 for at in self._messages if now - at < 5)
        info = f"changed {now - self._changed:.0f}s ago · live feed {recent} msg/5s" if fresh else ""
        return {"image": self._image if fresh else "", "error": self._error, "info": info}

    async def _run(self) -> None:
        try:
            from playwright.async_api import async_playwright

            async with async_playwright() as playwright:
                # The full browser rather than the stripped headless shell, so the page behaves as in Chrome.
                browser = await playwright.chromium.launch(channel="chromium")
                try:
                    await self._watch(browser)
                finally:
                    await browser.close()
        except Exception as error:  # never let the picture disturb the bot
            self._failed = time.monotonic()
            self._error = str(error).strip().split("\n")[0][:200]

    async def _watch(self, browser) -> None:
        major = browser.version.split(".")[0]
        page = await browser.new_page(
            viewport={"width": 412, "height": 900},
            device_scale_factor=2,
            color_scheme="dark",
            # Without "HeadlessChrome" in it: some live feeds ignore headless visitors.
            user_agent=f"Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/{major}.0.0.0 Safari/537.36",
        )
        page.on("websocket", lambda ws: ws.on("framereceived", lambda _: self._messages.append(time.monotonic())))
        shown = 0
        while time.monotonic() - self._asked < IDLE_SECONDS:
            start = int(time.time()) // 300 * 300
            try:
                if start != shown:
                    self._image = ""
                    url = f"https://polymarket.com/event/btc-updown-5m-{start}"
                    await page.goto(url, wait_until="domcontentloaded", timeout=30000)
                    shown = start
                label = page.get_by_text(re.compile(r"^price to beat$", re.I)).filter(visible=True).first
                await label.wait_for(timeout=15000)
                top = max((await label.bounding_box())["y"] - 12, 0)
                shot = await page.screenshot(type="jpeg", quality=80, clip={"x": 0, "y": top, "width": 412, "height": 96})
                image = base64.b64encode(shot).decode()
                self._taken = time.monotonic()
                if image != self._image:
                    self._image, self._changed = image, self._taken
                self._error = ""
            except Exception as error:
                self._error = str(error).strip().split("\n")[0][:200]
                shown = 0  # load the page again
            await asyncio.sleep(SHOT_EVERY)

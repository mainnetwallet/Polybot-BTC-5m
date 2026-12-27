"""A picture of Polymarket's own price row, taken by a headless browser on this machine. Display only.

Needs `pip install playwright` and `playwright install chromium`; without them the answer says so.
The browser starts when the app asks and closes after 30 idle seconds.
"""

from __future__ import annotations

import asyncio
import base64
import logging
import os
import re
import tempfile
import time

logger = logging.getLogger(__name__)

# Popups that cover the page: dialogs, and fixed layers over most of the screen. Never the price row itself.
# Returns None when there is none, else the popup's first words. With hide=true they are also hidden.
OVERLAY_JS = """(hide) => {
  let text = null;
  for (const e of document.querySelectorAll('body *')) {
    const s = getComputedStyle(e);
    if (s.display === 'none' || s.visibility === 'hidden' || s.opacity === '0') continue;
    const r = e.getBoundingClientRect();
    if (!r.width || !r.height) continue;
    const dialog = e.matches('[role=dialog], [role=alertdialog], [aria-modal=true]');
    const cover = s.position === 'fixed' && r.width >= innerWidth * 0.9 && r.height >= innerHeight * 0.6;
    if (!dialog && !cover) continue;
    if (e.textContent.toLowerCase().includes('price to beat')) continue;
    text = text || e.innerText.trim().replace(/\\s+/g, ' ').slice(0, 60);
    if (hide) e.style.setProperty('display', 'none', 'important');
  }
  return text;
}"""
STUCK_PICTURE = os.path.join(tempfile.gettempdir(), "polybot-price-stuck.png")

IDLE_SECONDS = 30
RETRY_SECONDS = 30
FRAME_EVERY = 1 / 15  # at most 15 pictures a second
STILL_DIGITS_JS = """() => {
  // The price's digits roll on every change, and the price never stops changing: show them still.
  document.querySelectorAll('number-flow-react, number-flow').forEach(function (f) {
    if (f.__still) return;
    f.__still = true;
    Object.defineProperty(f, '_animated', { configurable: true, get: function () { return false; }, set: function () {} });
    f.computedAnimated = false;
    if (f.shadowRoot) f.shadowRoot.getAnimations().forEach(function (a) { try { a.finish(); } catch (e) {} });
  });
}"""
STUCK_SECONDS = 10  # the price moves all the time: an unchanged picture this long means the page froze
WARN_SECONDS = 3


class PriceView:
    def __init__(self) -> None:
        self._task: asyncio.Task | None = None
        self._asked = self._taken = 0.0
        self._failed = float("-inf")
        self._error = ""
        self._image = b""
        self._seq = 0  # goes up each time the picture changes
        self._changed = 0.0
        self._popup: str | None = None  # first words of a popup closed on this page
        self._stream = "price stream not requested"

    def frame(self) -> tuple[int, bytes, str, str]:
        """(sequence number, JPEG or b"", error, how old the picture is). Asking keeps the browser open."""
        now = self._asked = time.monotonic()
        if (self._task is None or self._task.done()) and now - self._failed >= RETRY_SECONDS:
            self._image, self._error = b"", ""
            self._task = asyncio.get_running_loop().create_task(self._run())
        if not self._image or now - self._taken >= 10:
            return self._seq, b"", self._error, ""
        age = now - self._changed
        info = f"changed {age:.0f}s ago" if age < WARN_SECONDS else f"STUCK {age:.0f}s: do not trade on this picture"
        if age >= WARN_SECONDS:
            info += f" ({self._stream})"
        if self._popup is not None:
            info += f" · closed popup: {self._popup or 'no text'}"
        return self._seq, self._image, self._error, info

    def read(self) -> dict:
        _, image, error, info = self.frame()
        return {"image": base64.b64encode(image).decode(), "error": error, "info": info}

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
        # What happens to the request that carries the live price: the clue when the picture freezes.
        def stream(request, state: str) -> None:
            if "RealtimeUnifiedService" in request.url and request.method != "OPTIONS":
                self._stream = f"price stream {state}"

        page.on("response", lambda response: stream(response.request, f"HTTP {response.status}"))
        page.on("requestfinished", lambda request: stream(request, "ended"))
        page.on("requestfailed", lambda request: stream(request, f"failed: {request.failure}"))
        checked = 0.0
        shown = 0
        while time.monotonic() - self._asked < IDLE_SECONDS:
            start = int(time.time()) // 300 * 300
            began = time.monotonic()
            try:
                if start != shown:
                    self._image = b""
                    self._popup, self._stream = None, "price stream not requested"
                    url = f"https://polymarket.com/event/btc-updown-5m-{start}"
                    await page.goto(url, wait_until="domcontentloaded", timeout=30000)
                    shown = start
                label = page.get_by_text(re.compile(r"^price to beat$", re.I)).filter(visible=True).first
                await label.wait_for(timeout=15000)
                if began - checked >= 1:
                    checked = began
                    popup = await page.evaluate(OVERLAY_JS, False)
                    if popup is not None:
                        self._popup = popup
                        logger.warning("price view: closing a popup on the page: %r", popup)
                        await page.keyboard.press("Escape")  # lets the page close it itself
                        await page.wait_for_timeout(400)
                        await page.evaluate(OVERLAY_JS, True)  # whatever stayed
                await page.evaluate(STILL_DIGITS_JS)
                top = max((await label.bounding_box())["y"] - 12, 0)
                shot = await page.screenshot(type="jpeg", quality=80, clip={"x": 0, "y": top, "width": 412, "height": 96})
                self._taken = time.monotonic()
                if shot != self._image:
                    self._image, self._changed = shot, self._taken
                    self._seq += 1
                elif self._taken - self._changed >= STUCK_SECONDS:
                    logger.warning("price view frozen (%s, popup %r); picture: %s", self._stream, self._popup, STUCK_PICTURE)
                    await page.screenshot(path=STUCK_PICTURE)
                    shown = 0  # load the page again
                self._error = ""
            except Exception as error:
                self._error = str(error).strip().split("\n")[0][:200]
                shown = 0  # load the page again
            await asyncio.sleep(max(FRAME_EVERY - (time.monotonic() - began), 0.01))

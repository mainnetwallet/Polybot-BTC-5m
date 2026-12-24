"""BTC/USD reference price feed and the per-window "price to beat".

Polymarket's 5-minute BTC markets resolve UP when the Chainlink BTC/USD *60-second TWAP* at the
window end is >= the same TWAP at the window start (the "price to beat"); this has been the rule
since 2026-08-14 (docs.polymarket.com changelog). The plain spot price is NOT what the site shows.
Only official Polymarket data is used here, with no estimates:
  * current price  -> Chainlink BTC/USD 60s TWAP stream from Polymarket's PolyBolt live-data socket
                      (channel ``price.crypto.twap``, filter ``btcusd`` / 60s; needs CLOB API credentials plus a
                      Chainlink Data Streams key, CHAINLINK_API_KEY).
                      The old RTDS socket no longer serves price topics (it answers "moved to PolyBolt").
  * price to beat  -> the event's ``eventMetadata.priceToBeat`` from the Gamma API; until that is
                      published, ``openPrice`` of the endpoint the Polymarket website itself calls
                      (``crypto-price`` with ``twapEnabled=true&twapLookbackSeconds=60``; no key needed).
                      Without the TWAP parameters that endpoint returns a different, non-settlement price.
Order of preference: Gamma, then the website value (rechecked until Gamma publishes), then the official
TWAP60 stream tick stamped at the window start. Never a spot/exchange price or an estimate. If none is
available the price to beat is shown as missing (reason in `price_to_beat_error`).

Besides the dashboard, ``gap_inputs`` feeds the risk manager's price-gap rule (buy only when BTC is
already ``min_price_gap_usd`` beyond the price to beat). It never raises; every failure degrades to
"no value" and the rule then fails closed.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from datetime import timezone
from collections import deque
from pathlib import Path

import httpx
import websockets

from app import clock
from app.config.settings import Settings
from app.market_discovery.types import MarketInfo
from app.strategy.hint import sigma_per_sqrt_s

logger = logging.getLogger(__name__)

STALE_AFTER_MS = 10_000
FIRST_TICK_TIMEOUT_SECONDS = 8.0  # no BTC tick this long after subscribing -> try the next subscription form
TICK_SILENCE_RECONNECT_SECONDS = 15.0  # stream was alive but went quiet -> reconnect
RTDS_OPEN_TOLERANCE_MS = 1_000  # max distance between the window start and the RTDS tick used as its open
TREND_ANCHOR_TOLERANCE_MS = 3_000  # same lookup for the trend guard's older window starts (ticks are ~1/s)
TREND_ANCHOR_RETRY_MS = 5_000  # a missing anchor tick (no history yet) is looked up again after this long
TICK_HISTORY = 7_300  # ~2 hours of one-per-second TWAP ticks: window-start lookups and the dashboard candle history
TICK_FLUSH_SECONDS = 5.0  # how often new ticks are appended to the history file
OPEN_LOOKUP_RETRY_SECONDS = 1.0  # keeps asking until the official value is published
WEB_OPEN_RECHECK_SECONDS = 5.0  # a website value is rechecked (Gamma first) this often
WEB_SOURCE = "polymarket-web"
WEB_PRICE_POLL_SECONDS = 2.0  # display-only live price while the stream has nothing
WEB_PRICE_ERROR_BACKOFF_SECONDS = 10.0  # e.g. rate limited
BROWSER_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
    "Origin": "https://polymarket.com",
    "Referer": "https://polymarket.com/",
}
# Both variants are the same official PolyBolt stream; they only differ in whether the connection sends an
# Origin header, so a server/proxy quirk on one form cannot leave the price blank.
_WS_VARIANT_COUNT = 2
POLYBOLT_CHANNEL = "price.crypto.twap"  # Chainlink BTC/USD 60s TWAP, the series Polymarket settles on
POLYBOLT_FILTER = {"symbol": "btcusd", "window_seconds": 60, "provider": "chainlink"}  # provider is mandatory


def _now_ms() -> int:
    return clock.now_ms()


def _to_float(value) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


class BtcPriceFeed:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._latest: tuple[int, float] | None = None  # (timestamp_ms, price) from the RTDS stream
        self._connected = False
        self._last_error: str | None = None
        self._reconnects = 0
        self._messages = 0  # BTC ticks received
        self._creds: tuple[str, str, str] | None = None
        self._sub_mode = 0  # connection variant that last produced data
        self._beat_error: str | None = None
        self._refusal: str | None = None  # why the server refused the current connection's subscription
        self._web_checked_at: dict[str, float] = {}
        # (market_id, price, timestamp_ms) from the website's price history: shown on screen only, never traded on
        self._web_price: tuple[str, float, int] | None = None
        self._running = False
        self._tasks: list[asyncio.Task] = []
        self._market: MarketInfo | None = None
        self._market_changed = asyncio.Event()
        # market_id -> (price, source) (source is always "polymarket")
        self._opens: dict[str, tuple[float, str]] = {}
        # recent RTDS TWAP60 ticks (ts_ms, price) and the window-start values read from them
        self._ticks: deque[tuple[int, float]] = deque(maxlen=TICK_HISTORY)
        self._rtds_opens: dict[str, tuple[float, str]] = {}
        # (market_id, markets) -> TWAP60 price at the start of the oldest of the last `markets` windows
        self._trend_anchors: dict[tuple[str, int], float] = {}
        self._trend_anchor_retry_at: dict[tuple[str, int], int] = {}
        # volatility for the one-tap direction hint, recomputed at most once a second
        self._sigma_cache: tuple[int, float | None] = (0, None)
        self._http: httpx.AsyncClient | None = None
        # real ticks are also kept on disk so the dashboard's candle history survives a restart
        path = (settings.btc_tick_history_file or "").strip()
        self._history_path: Path | None = Path(path) if path else None
        self._unsaved: list[tuple[int, float]] = []
        self._last_flush = time.monotonic()

    # ------------------------------------------------------------------ public
    @property
    def latest(self) -> tuple[int, float] | None:
        return self._latest

    def set_market(self, market: MarketInfo | None) -> None:
        self._market = market
        self._market_changed.set()

    async def start(self) -> None:
        if self._running or not self._settings.btc_price_enabled:
            return
        self._running = True
        self._load_history()
        self._http = httpx.AsyncClient(
            timeout=httpx.Timeout(5.0),
            headers=BROWSER_HEADERS,
            follow_redirects=True,
        )
        self._tasks = [
            asyncio.create_task(self._stream(), name="btc-price-ws"),
            asyncio.create_task(self._open_price_loop(), name="btc-open-price"),
            asyncio.create_task(self._web_price_loop(), name="btc-web-price"),
        ]

    async def stop(self) -> None:
        self._running = False
        self._flush_history()
        self._market_changed.set()
        for task in self._tasks:
            task.cancel()
        for task in self._tasks:
            try:
                await task
            except asyncio.CancelledError:
                pass
        self._tasks = []
        self._connected = False
        if self._http is not None:
            await self._http.aclose()
            self._http = None

    def price_to_beat(self, market: MarketInfo | None) -> tuple[float, str] | None:
        """Polymarket's official price to beat for this window, or None until it is published."""
        if market is None:
            return None
        official = self._opens.get(market.market_id)
        if official is not None:
            return official
        return self._rtds_open(market)

    def gap_inputs(self, market: MarketInfo | None) -> tuple[float | None, float | None, str]:
        """(current price, price to beat, reason) for the risk manager's price-gap rule.

        Both prices are the same official Chainlink TWAP60 series Polymarket settles on. A stale
        tick or a missing price to beat returns None for the unusable value plus a reason.
        """
        if not self._settings.btc_price_enabled:
            return None, None, "BTC price feed is disabled (BTC_PRICE_ENABLED=false)"
        latest = self._latest
        if latest is None:
            return None, None, "no BTC price tick received yet"
        age_ms = _now_ms() - latest[0]
        if age_ms > STALE_AFTER_MS:
            return None, None, f"BTC price is stale ({age_ms / 1000:.0f}s old)"
        beat = self.price_to_beat(market)
        if beat is None:
            return latest[1], None, "price to beat is not available yet"
        return latest[1], beat[0], ""

    def trend_anchor(self, market: MarketInfo | None, markets: int) -> float | None:
        """TWAP60 price at the start of the oldest of the last `markets` windows (this one included).

        Feeds the trend guard: current price minus this = how far BTC moved over those windows. It comes
        from the real RTDS ticks the feed has seen (kept on disk when BTC_TICK_HISTORY_FILE is set), never
        from a guess: None when the history does not reach back that far yet. The result is cached per
        market, and a miss is retried every few seconds, so calling this on every book event stays cheap.
        """
        if market is None or markets < 1:
            return None
        if markets == 1:
            beat = self.price_to_beat(market)
            return beat[0] if beat else None
        key = (market.market_id, markets)
        cached = self._trend_anchors.get(key)
        if cached is not None:
            return cached
        now = _now_ms()
        if now < self._trend_anchor_retry_at.get(key, 0):
            return None
        window_start_ms = int(market.window_start.replace(tzinfo=timezone.utc).timestamp() * 1000)
        start_ms = window_start_ms - (markets - 1) * int(market.duration_seconds * 1000)
        best: tuple[int, float] | None = None
        for ts_ms, price in self._ticks:
            if start_ms <= ts_ms <= start_ms + TREND_ANCHOR_TOLERANCE_MS and (best is None or ts_ms < best[0]):
                best = (ts_ms, price)
        if best is None:
            self._trend_anchor_retry_at[key] = now + TREND_ANCHOR_RETRY_MS
            while len(self._trend_anchor_retry_at) > 24:
                self._trend_anchor_retry_at.pop(next(iter(self._trend_anchor_retry_at)))
            return None
        self._trend_anchors[key] = best[1]
        while len(self._trend_anchors) > 24:
            self._trend_anchors.pop(next(iter(self._trend_anchors)))
        return best[1]

    def _load_history(self) -> None:
        """Read the ticks saved by earlier runs (real ones only, newest ~2 hours) and rewrite the file compactly."""
        path = self._history_path
        if path is None or not path.exists():
            return
        cutoff = _now_ms() - TICK_HISTORY * 1000
        rows: dict[int, float] = {}
        try:
            with path.open("r", encoding="utf-8") as handle:
                for line in handle:
                    ts_text, _, price_text = line.strip().partition(",")
                    try:
                        ts_ms, price = int(ts_text), float(price_text)
                    except ValueError:
                        continue  # a half-written line from a crash: skip it
                    if ts_ms >= cutoff and price > 0:
                        rows[ts_ms] = price
        except OSError as exc:
            logger.warning("btc tick history not read: %s", exc)
            return
        saved = sorted(rows.items())[-TICK_HISTORY:]
        merged = sorted([*saved, *((ts, p) for ts, p in self._ticks if ts not in rows)])
        self._ticks.clear()
        self._ticks.extend(merged[-TICK_HISTORY:])
        try:
            with path.open("w", encoding="utf-8") as handle:
                handle.writelines(f"{ts_ms},{price}\n" for ts_ms, price in saved)
        except OSError as exc:
            logger.warning("btc tick history not rewritten: %s", exc)
        logger.info("btc tick history loaded: %d ticks", len(saved))

    def _flush_history(self) -> None:
        path = self._history_path
        if path is None or not self._unsaved:
            return
        rows, self._unsaved = self._unsaved, []
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as handle:
                handle.writelines(f"{ts_ms},{price}\n" for ts_ms, price in rows)
        except OSError as exc:
            logger.warning("btc tick history not saved: %s", exc)

    def recent_ticks(self, since_ms: int | None = None, limit: int = TICK_HISTORY) -> list[tuple[int, float]]:
        """Recent official TWAP60 ticks (ts_ms, price), oldest first, one per timestamp.

        Feeds the dashboard's candle chart so it shows history from before the page was opened.
        """
        seen: dict[int, float] = {}
        for ts_ms, price in self._ticks:
            if since_ms is not None and ts_ms < since_ms:
                continue
            seen[ts_ms] = price  # a repeated timestamp keeps the latest value
        rows = sorted(seen.items())
        return rows[-limit:] if limit > 0 else []

    def _rtds_open(self, market: MarketInfo) -> tuple[float, str] | None:
        """TWAP60 tick stamped at the window start (== Polymarket's price to beat), if we saw it."""
        cached = self._rtds_opens.get(market.market_id)
        if cached is not None:
            return cached
        start_ms = int(market.window_start.replace(tzinfo=timezone.utc).timestamp() * 1000)
        # The price to beat is the TWAP60 value stamped AT the window start: the first tick at or after it.
        # (Taking the nearest tick could pick the one just before the start, ~1 s older = about $1 off.)
        best: tuple[int, float] | None = None
        for ts_ms, price in self._ticks:
            if start_ms <= ts_ms <= start_ms + RTDS_OPEN_TOLERANCE_MS and (best is None or ts_ms < best[0]):
                best = (ts_ms, price)
        if best is None:
            return None  # never guess from a neighbouring tick: wait for it or for Gamma's official value
        found = (best[1], "polymarket-rtds")
        self._rtds_opens[market.market_id] = found
        while len(self._rtds_opens) > 24:
            self._rtds_opens.pop(next(iter(self._rtds_opens)))
        return found

    def volatility(self) -> float | None:
        """Recent volatility of the TWAP60 series in USD per sqrt(second) (None until there is history).

        Feeds the one-tap direction hint. Cached for one second because the hint is built on every book event.
        """
        now = _now_ms()
        cached_at, cached = self._sigma_cache
        if now - cached_at < 1_000:
            return cached
        value = sigma_per_sqrt_s(self._ticks, now)
        self._sigma_cache = (now, value)
        return value

    def snapshot(self, market: MarketInfo | None) -> dict:
        latest = self.latest
        now = _now_ms()
        price = latest[1] if latest else None
        age_ms = now - latest[0] if latest else None
        source, connected, last_error = "chainlink-twap60", self._connected, self._last_error
        web = self._web_price
        if not self._stream_is_fresh() and market is not None and web is not None and web[0] == market.market_id:
            price, age_ms, source, connected = web[1], now - web[2], WEB_SOURCE, True
            last_error = (
                "Price shown from polymarket.com (display only). Buy filters and auto trade need "
                f"CHAINLINK_API_KEY. Stream: {self._last_error or 'no ticks'}"
            )
        beat = self.price_to_beat(market)
        beat_price = beat[0] if beat else None
        diff = price - beat_price if price is not None and beat_price is not None else None
        return {
            "price": price,
            "price_to_beat": beat_price,
            "price_to_beat_source": beat[1] if beat else None,
            "diff": diff,
            "age_ms": age_ms,
            "stale": age_ms is None or age_ms > STALE_AFTER_MS,
            "connected": connected,
            "enabled": self._settings.btc_price_enabled,
            "price_source": source,
            "last_error": last_error,
            "ticks": self._messages,
            "reconnects": self._reconnects,
            "ws_mode": self._sub_mode,
            "price_to_beat_error": self._beat_error if beat is None else None,
        }

    # ----------------------------------------------------------------- internals
    def _trim_opens(self) -> None:
        while len(self._opens) > 24:
            self._opens.pop(next(iter(self._opens)))

    def _record(self, ts_ms: int, price: float) -> None:
        self._ticks.append((ts_ms, price))  # kept even if out of order: only used for window-start lookups
        if self._history_path is not None:
            self._unsaved.append((ts_ms, price))
            if time.monotonic() - self._last_flush >= TICK_FLUSH_SECONDS:
                self._last_flush = time.monotonic()
                self._flush_history()
        if self._latest is not None and ts_ms < self._latest[0]:
            return  # out-of-order tick
        self._latest = (ts_ms, price)

    def handle_message(self, raw: str) -> None:
        """Parse an RTDS frame. Accepts single updates and the initial batch."""
        try:
            message = json.loads(raw)
        except json.JSONDecodeError:
            return
        if not isinstance(message, dict):
            return
        status = message.get("statusCode")
        if isinstance(status, int) and status >= 400:
            body = message.get("body")
            text = body.get("message") if isinstance(body, dict) else body
            self._last_error = f"server error {status}: {text}"
            return
        if message.get("code") == "chainlink_key_required":
            self._last_error = self._refusal = (
                "PolyBolt needs a Chainlink API key for the BTC price feed: set CHAINLINK_API_KEY in .env "
                "(the Username of your Chainlink Data Streams credentials, app.chain.link) and restart"
            )
            return
        if message.get("op") == "error" or message.get("error"):
            self._last_error = self._refusal = (
                f"server error: {message.get('error') or message.get('message') or message.get('code') or message}"
            )
            return
        # Only the Chainlink topic is ever subscribed, so the topic string is not checked: the
        # history batch can carry a different type/topic label than live updates.
        payload = message.get("payload")
        if not isinstance(payload, dict):
            return
        symbol = str(payload.get("symbol") or "").lower()
        if symbol and not symbol.startswith("btc"):
            return
        rows = payload.get("data")
        if isinstance(rows, list):
            for row in rows:
                if isinstance(row, dict):
                    self._ingest(row)
        else:
            self._ingest(payload)

    def _ingest(self, row: dict) -> None:
        price = _to_float(row.get("full_accuracy_value"))
        if price is None:
            price = _to_float(row.get("value"))
        if price is None:
            price = _to_float(row.get("price"))
        if price is None:
            return
        self._messages += 1
        self._last_error = None
        try:
            ts_ms = int(row.get("timestamp"))
        except (TypeError, ValueError):
            ts_ms = _now_ms()
        self._record(ts_ms, price)

    @staticmethod
    def _subscribe_frame(mode: int = 0) -> str:
        """PolyBolt subscription frame: Chainlink BTC/USD 60s TWAP (the series Polymarket settles on)."""
        return json.dumps(
            {"op": "subscribe", "subscriptions": [{"channel": POLYBOLT_CHANNEL, "filter": dict(POLYBOLT_FILTER)}]}
        )

    @staticmethod
    def _auth_frame(creds: tuple[str, str, str], chainlink_key: str = "") -> str:
        key, secret, passphrase = creds
        frame: dict = {"op": "auth", "auth": {"apiKey": key, "secret": secret, "passphrase": passphrase}}
        if chainlink_key:
            # PolyBolt wants the Chainlink Data Streams key as a top-level field next to the CLOB credentials.
            frame["chainlink_api_key"] = chainlink_key
        return json.dumps(frame)

    def _derive_credentials(self) -> tuple[str, str, str]:
        from py_clob_client_v2 import ClobClient

        s = self._settings
        client = ClobClient(
            host=s.clob_base_url,
            chain_id=s.polymarket_chain_id,
            key=s.polymarket_private_key,
            signature_type=s.polymarket_signature_type,
            funder=s.polymarket_funder_address or None,
        )
        creds = client.create_or_derive_api_key()
        return creds.api_key, creds.api_secret, creds.api_passphrase

    async def _credentials(self) -> tuple[str, str, str]:
        """CLOB API credentials PolyBolt needs for price channels: the .env values, else derived from the key."""
        if self._creds is not None:
            return self._creds
        s = self._settings
        key, secret, passphrase = (s.polymarket_api_key.strip(), s.polymarket_api_secret.strip(), s.polymarket_api_passphrase.strip())
        if key and secret and passphrase:
            self._creds = (key, secret, passphrase)
            return self._creds
        if not s.polymarket_private_key.strip():
            raise RuntimeError(
                "PolyBolt price feed needs CLOB API credentials: set POLYMARKET_API_KEY / POLYMARKET_API_SECRET / "
                "POLYMARKET_API_PASSPHRASE (or POLYMARKET_PRIVATE_KEY so they can be derived)"
            )
        self._creds = await asyncio.to_thread(self._derive_credentials)
        return self._creds

    def _connect(self, mode: int = 0):
        kwargs: dict = dict(
            # The server pings every ~25s and the websockets library answers protocol pings itself; no
            # client heartbeat is needed (the old RTDS text "PING" is gone).
            ping_interval=None,
            close_timeout=5,
            open_timeout=10,
            max_size=2**22,
        )
        if mode % 2 == 1:
            kwargs["origin"] = "https://polymarket.com"
        return websockets.connect(self._settings.polybolt_ws_url, **kwargs)

    async def _stream(self) -> None:
        backoff = 0.5
        mode = self._sub_mode
        while self._running:
            got_tick = False
            try:
                creds = await self._credentials()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self._last_error = f"{type(exc).__name__}: {exc}"
                logger.warning("btc price credentials unavailable: %s", self._last_error)
                await asyncio.sleep(15.0)  # do not hammer the API-key endpoint
                continue
            try:
                self._refusal = None
                async with self._connect(mode) as ws:
                    await ws.send(self._auth_frame(creds, self._settings.chainlink_api_key.strip()))
                    await ws.send(self._subscribe_frame(mode))
                    self._connected = True
                    logger.info("btc price ws connected (mode %s)", mode)
                    opened = time.monotonic()
                    ticks_seen = self._messages
                    last_tick = opened
                    while self._running:
                        now = time.monotonic()
                        if self._messages != ticks_seen:
                            ticks_seen = self._messages
                            last_tick = now
                            if not got_tick:
                                got_tick = True
                                self._sub_mode = mode
                                backoff = 0.5
                                logger.info("btc price ws streaming (mode %s)", mode)
                        elif not got_tick and now - opened > FIRST_TICK_TIMEOUT_SECONDS:
                            raise RuntimeError(f"no BTC/USD ticks {FIRST_TICK_TIMEOUT_SECONDS:.0f}s after subscribing (mode {mode})")
                        elif got_tick and now - last_tick > TICK_SILENCE_RECONNECT_SECONDS:
                            raise RuntimeError("BTC/USD stream went silent")
                        try:
                            raw = await asyncio.wait_for(ws.recv(), timeout=1.0)
                        except (TimeoutError, asyncio.TimeoutError):
                            continue
                        if isinstance(raw, bytes):
                            raw = raw.decode("utf-8", errors="replace")
                        if not raw.strip() or raw.strip().upper() in ("PING", "PONG"):
                            continue
                        self.handle_message(raw)
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                self._last_error = self._refusal or f"{type(exc).__name__}: {exc}"
                self._reconnects += 1
                logger.warning("btc price ws error: %s", self._last_error)
                if not got_tick:
                    mode = (mode + 1) % _WS_VARIANT_COUNT  # nothing from this form: try the next one
            finally:
                self._connected = False
            if self._running:
                await asyncio.sleep(backoff if got_tick else 1.0)
                backoff = min(backoff * 2, 10.0)

    async def _open_price_loop(self) -> None:
        """Fetch Polymarket's official price to beat for the current window.

        Keeps asking until the website endpoint publishes it; there is no substitute value.
        """
        while self._running:
            self._market_changed.clear()  # before reading the market, so a change during the fetch is not lost
            market = self._market
            if market is not None:
                await self._refresh_open_price(market)
            try:
                await asyncio.wait_for(self._market_changed.wait(), timeout=OPEN_LOOKUP_RETRY_SECONDS)
            except (TimeoutError, asyncio.TimeoutError):
                pass

    async def _refresh_open_price(self, market: MarketInfo) -> None:
        """Look up the price to beat; a website value stays under review until Gamma confirms it."""
        known = self._opens.get(market.market_id)
        if known is not None:
            if known[1] != WEB_SOURCE:
                return
            if time.monotonic() - self._web_checked_at.get(market.market_id, 0.0) < WEB_OPEN_RECHECK_SECONDS:
                return
        found = await self._fetch_open_price(market)
        self._web_checked_at = {market.market_id: time.monotonic()}
        if found is None:
            if known is not None:
                self._beat_error = None  # the website value is still good
            return
        if known is not None and abs(known[0] - found[0]) > 0.01:
            logger.warning("price to beat %s changed: %s (%s) -> %s (%s)", market.slug, *known, *found)
        self._opens[market.market_id] = found
        self._trim_opens()
        self._beat_error = None
        if found != known:
            logger.info("price to beat %s = %s (%s)", market.slug, found[0], found[1])

    async def _fetch_open_price(self, market: MarketInfo) -> tuple[float, str] | None:
        """Official price to beat for this window: Gamma, else the website's TWAP60 openPrice, else None."""
        if self._http is None:
            return None
        found = await self._fetch_open_price_gamma(market)
        return found if found is not None else await self._fetch_open_price_website(market)

    async def _fetch_open_price_website(self, market: MarketInfo) -> tuple[float, str] | None:
        """``openPrice`` from the endpoint the event page calls, asked for the 60 s TWAP series."""
        assert self._http is not None
        variant = {300: "fiveminute", 900: "fifteen"}.get(int(market.duration_seconds))
        if not variant:
            return None
        gamma_error = self._beat_error
        try:
            data = await self._website_window(market, variant)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            self._beat_error = f"{gamma_error}; website: {type(exc).__name__}: {exc}"
            return None
        value = _to_float(data.get("openPrice")) if isinstance(data, dict) else None
        if value is None:
            self._beat_error = f"{gamma_error}; website: no openPrice yet"
            return None
        return value, WEB_SOURCE

    async def _website_window(self, market: MarketInfo, variant: str, endpoint: str = "crypto-price"):
        assert self._http is not None
        base = self._settings.crypto_price_api_url
        response = await self._http.get(
            base if endpoint == "crypto-price" else f"{base.rsplit('/', 1)[0]}/{endpoint}",
            params={
                "symbol": "BTC",
                "eventStartTime": market.window_start.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "variant": variant,
                "endDate": market.window_end.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "twapEnabled": "true",
                "twapLookbackSeconds": 60,
            },
        )
        response.raise_for_status()
        return response.json()

    def _stream_is_fresh(self) -> bool:
        return self._latest is not None and _now_ms() - self._latest[0] <= STALE_AFTER_MS

    async def _refresh_web_price(self, market: MarketInfo) -> bool:
        """Read the running window's newest ``price-history`` point (False = request failed).

        ``crypto-price`` keeps closePrice null until the window ends, so it cannot be used here.
        """
        variant = {300: "fiveminute", 900: "fifteen"}.get(int(market.duration_seconds))
        if not variant or self._http is None:
            return True
        try:
            data = await self._website_window(market, variant, "price-history")
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.debug("website live price unavailable: %s", exc)
            return False
        points = []
        for row in data if isinstance(data, list) else []:
            if isinstance(row, dict):
                ts_ms, price = _to_float(row.get("timestamp")), _to_float(row.get("value"))
                if ts_ms is not None and price is not None:
                    points.append((int(ts_ms), price))
        if points:
            ts_ms, price = max(points)
            self._web_price = (market.market_id, price, ts_ms)  # age = age of the data itself
        return True

    async def _web_price_loop(self) -> None:
        while self._running:
            delay = WEB_PRICE_POLL_SECONDS
            market = self._market
            if market is not None and not self._stream_is_fresh():
                if not await self._refresh_web_price(market):
                    delay = WEB_PRICE_ERROR_BACKOFF_SECONDS
            await asyncio.sleep(delay)

    async def _fetch_open_price_gamma(self, market: MarketInfo) -> tuple[float, str] | None:
        """``eventMetadata.priceToBeat`` of the event: the number the event page shows (TWAP60 at start)."""
        assert self._http is not None
        slug = market.event_slug or market.slug
        try:
            response = await self._http.get(
                f"{self._settings.gamma_base_url.rstrip('/')}/events",
                params={"slug": slug},
            )
            response.raise_for_status()
            data = response.json()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            self._beat_error = f"gamma: {type(exc).__name__}: {exc}"
            logger.warning("price-to-beat unavailable: %s", self._beat_error)
            return None
        events = data if isinstance(data, list) else [data]
        for event in events:
            if not isinstance(event, dict):
                continue
            holders = [event] + [m for m in (event.get("markets") or []) if isinstance(m, dict)]
            for holder in holders:
                metadata = holder.get("eventMetadata")
                if isinstance(metadata, str):
                    try:
                        metadata = json.loads(metadata)
                    except json.JSONDecodeError:
                        metadata = None
                if isinstance(metadata, dict):
                    value = _to_float(metadata.get("priceToBeat"))
                    if value is not None:
                        return value, "polymarket"
        self._beat_error = "gamma: priceToBeat not published yet"
        return None

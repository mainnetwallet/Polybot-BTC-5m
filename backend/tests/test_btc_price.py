from __future__ import annotations

import json
import time
from datetime import datetime, timedelta, timezone

from app.config.settings import Settings
from app.market_data.btc_price import BtcPriceFeed
from app.market_discovery.types import MarketInfo


def _market(start: datetime) -> MarketInfo:
    return MarketInfo(
        market_id="m1",
        slug="btc-updown-5m-x",
        event_slug="btc-updown-5m-x",
        series_id="s",
        window_start=start,
        window_end=start + timedelta(seconds=300),
        up_token_id="u",
        down_token_id="d",
    )


def _frame(ts_ms: int, value: float, symbol: str = "btcusd") -> str:
    return json.dumps(
        {
            "v": 1,
            "channel": "price.crypto.twap",
            "seq": 1,
            "ts": ts_ms,
            "payload": {"symbol": symbol, "timestamp": ts_ms, "value": value, "window_seconds": 60},
        }
    )


def test_current_price_comes_from_latest_stream_tick():
    feed = BtcPriceFeed(Settings())
    feed.handle_message(_frame(1_000, 71_000.0))
    feed.handle_message(_frame(2_000, 71_050.5))
    feed.handle_message(_frame(1_500, 1.0))  # out-of-order tick is ignored
    assert feed.latest == (2_000, 71_050.5)
    assert feed.snapshot(None)["price"] == 71_050.5


def test_price_to_beat_is_the_rtds_tick_at_window_start_until_gamma_answers():
    start = datetime.now(timezone.utc).replace(microsecond=0, tzinfo=None)
    start_ms = int(start.replace(tzinfo=timezone.utc).timestamp() * 1000)
    feed = BtcPriceFeed(Settings())
    market = _market(start)
    feed.handle_message(_frame(start_ms - 5_000, 70_900.0))  # before the window: never used
    feed.handle_message(_frame(start_ms + 100, 71_000.0))  # official TWAP60 tick at the window start
    feed.handle_message(_frame(start_ms + 3_000, 71_040.0))
    snap = feed.snapshot(market)
    assert snap["price"] == 71_040.0
    assert snap["price_to_beat"] == 71_000.0
    assert snap["price_to_beat_source"] == "polymarket-rtds"
    assert snap["diff"] == 40.0

    # Gamma's official value replaces it once published
    feed._opens[market.market_id] = (71_001.25, "polymarket")
    snap = feed.snapshot(market)
    assert snap["price_to_beat"] == 71_001.25 and snap["price_to_beat_source"] == "polymarket"


def test_no_price_to_beat_without_a_tick_at_the_window_start():
    start = datetime.now(timezone.utc).replace(microsecond=0, tzinfo=None)
    start_ms = int(start.replace(tzinfo=timezone.utc).timestamp() * 1000)
    feed = BtcPriceFeed(Settings())
    feed.handle_message(_frame(start_ms + 30_000, 71_000.0))  # started mid-window: nothing is guessed
    snap = feed.snapshot(_market(start))
    assert snap["price_to_beat"] is None and snap["price_to_beat_source"] is None and snap["diff"] is None


def test_ignores_other_symbols_and_bad_frames():
    feed = BtcPriceFeed(Settings())
    feed.handle_message(_frame(1, 3000.0, symbol="ethusd"))
    feed.handle_message("not json")
    feed.handle_message(json.dumps({"channel": "price.crypto.twap", "payload": {"symbol": "btcusd", "value": "x"}}))
    assert feed.latest is None


def test_initial_batch_is_ingested():
    feed = BtcPriceFeed(Settings())
    feed.handle_message(
        json.dumps(
            {
                "channel": "price.crypto.twap",
                "snapshot": True,
                "payload": {"symbol": "btcusd", "data": [{"timestamp": 1, "value": 1.5}, {"timestamp": 2, "value": 2.5}]},
            }
        )
    )
    assert feed.latest == (2, 2.5)


def test_polybolt_frames_and_errors():
    feed = BtcPriceFeed(Settings())
    sub = json.loads(feed._subscribe_frame())
    assert sub["op"] == "subscribe"
    assert sub["subscriptions"] == [
        {"channel": "price.crypto.twap", "filter": {"symbol": "btcusd", "window_seconds": 60, "provider": "chainlink"}}
    ]
    auth = json.loads(feed._auth_frame(("k", "s", "p")))
    assert auth == {"op": "auth", "auth": {"apiKey": "k", "secret": "s", "passphrase": "p"}}
    # the exact decimal string is preferred over the float value
    feed.handle_message(
        json.dumps(
            {"channel": "price.crypto.twap", "payload": {"symbol": "btcusd", "timestamp": 5, "value": 1.0, "full_accuracy_value": "78803.715261094"}}
        )
    )
    assert feed.latest == (5, 78803.715261094)
    # a server error frame is surfaced, not silently dropped
    feed.handle_message(json.dumps({"body": {"message": "Price topics moved to PolyBolt"}, "statusCode": 400}))
    assert "moved to PolyBolt" in (feed._last_error or "")


class _Resp:
    def __init__(self, data):
        self._data = data

    def raise_for_status(self):
        return None

    def json(self):
        return self._data


class _FakeHttp:
    def __init__(self, routes):
        self.routes = routes
        self.calls = []
        self.params = []

    async def get(self, url, params=None):
        self.calls.append(url)
        self.params.append(params)
        for key, data in self.routes.items():
            if key in url:
                if isinstance(data, Exception):
                    raise data
                return _Resp(data)
        raise RuntimeError("no route")


def test_official_price_to_beat_and_gap():
    start = datetime.now(timezone.utc).replace(microsecond=0, tzinfo=None)
    feed = BtcPriceFeed(Settings())
    feed.handle_message(_frame(int(time.time() * 1000), 71_050.0))
    market = _market(start)
    feed._opens[market.market_id] = (71_010.5, "polymarket")  # what the loop stores once Polymarket answers

    snap = feed.snapshot(market)
    assert snap["price_to_beat"] == 71_010.5
    assert snap["price_to_beat_source"] == "polymarket"
    assert round(snap["diff"], 2) == 39.5


async def test_price_to_beat_comes_from_gamma_event_metadata_first():
    start = datetime.now(timezone.utc).replace(microsecond=0, tzinfo=None)
    market = _market(start)
    feed = BtcPriceFeed(Settings())

    # Gamma publishes the TWAP-based price to beat; no other endpoint is consulted
    feed._http = _FakeHttp({"/events": [{"eventMetadata": {"priceToBeat": 70_123.45}}], "crypto-price": {"openPrice": 70_222.0}})
    assert await feed._fetch_open_price(market) == (70_123.45, "polymarket")
    assert not any("crypto-price" in url for url in feed._http.calls)  # the website open-price endpoint is never used

    # metadata as a JSON string / on the market object / numeric string are all accepted
    feed._http = _FakeHttp({"/events": [{"markets": [{"eventMetadata": json.dumps({"priceToBeat": "70123.5"})}]}]})
    assert await feed._fetch_open_price(market) == (70_123.5, "polymarket")

    # Gamma not published yet: the website's openPrice, always asked for the 60 s TWAP series
    feed._http = _FakeHttp({"/events": [{"eventMetadata": {"priceToBeat": None}}], "crypto-price": {"openPrice": 70_222.0}})
    assert await feed._fetch_open_price(market) == (70_222.0, "polymarket-web")
    sent = feed._http.params[-1]
    assert sent["twapEnabled"] == "true" and sent["twapLookbackSeconds"] == 60 and sent["variant"] == "fiveminute"

    feed._http = _FakeHttp({"/events": RuntimeError("down"), "crypto-price": RuntimeError("down")})
    assert await feed._fetch_open_price(market) is None
    assert "down" in feed.snapshot(market)["price_to_beat_error"]


async def test_gamma_replaces_the_website_price_to_beat():
    market = _market(datetime.now(timezone.utc).replace(microsecond=0, tzinfo=None))
    feed = BtcPriceFeed(Settings())
    feed._http = _FakeHttp({"/events": [{}], "crypto-price": {"openPrice": 70_222.0}})
    await feed._refresh_open_price(market)
    assert feed.price_to_beat(market) == (70_222.0, "polymarket-web")

    feed._http = _FakeHttp({"/events": [{"eventMetadata": {"priceToBeat": 70_223.0}}]})
    feed._web_checked_at.clear()  # the recheck interval has passed
    await feed._refresh_open_price(market)
    assert feed.price_to_beat(market) == (70_223.0, "polymarket")


def test_current_price_stream_is_the_twap60_channel():
    sub = json.loads(BtcPriceFeed._subscribe_frame(0))["subscriptions"][0]
    assert sub["channel"] == "price.crypto.twap"
    assert sub["filter"] == {"symbol": "btcusd", "window_seconds": 60, "provider": "chainlink"}
    assert BtcPriceFeed(Settings()).snapshot(None)["price_source"] == "chainlink-twap60"


def test_other_symbols_are_ignored():
    feed = BtcPriceFeed(Settings())
    feed.handle_message(_frame(5, 3000.0, symbol="ethusd"))
    feed.handle_message(_frame(6, 71_111.0))
    assert feed.latest == (6, 71_111.0)


def test_history_batch_with_any_topic_label_is_parsed():
    feed = BtcPriceFeed(Settings())
    batch = {"payload": {"data": [{"timestamp": 1000, "value": 71_000.5}, {"timestamp": 2000, "value": 71_001.5}], "symbol": "btcusd"}}
    feed.handle_message(json.dumps(batch))
    assert feed.latest == (2000, 71_001.5)


def test_price_to_beat_is_the_first_tick_at_or_after_the_window_start_not_the_nearest():
    start = datetime.now(timezone.utc).replace(microsecond=0, tzinfo=None)
    start_ms = int(start.replace(tzinfo=timezone.utc).timestamp() * 1000)
    feed = BtcPriceFeed(Settings())
    market = _market(start)
    feed.handle_message(_frame(start_ms - 100, 71_793.42))  # nearest, but stamped before the start
    assert feed.snapshot(market)["price_to_beat"] is None  # waits for the at/after-start tick
    feed.handle_message(_frame(start_ms + 600, 71_794.38))
    feed.handle_message(_frame(start_ms + 1_600, 71_795.0))
    assert feed.snapshot(market)["price_to_beat"] == 71_794.38


def test_price_to_beat_stays_missing_when_the_start_tick_was_missed():
    start = datetime.now(timezone.utc).replace(microsecond=0, tzinfo=None)
    start_ms = int(start.replace(tzinfo=timezone.utc).timestamp() * 1000)
    feed = BtcPriceFeed(Settings())
    market = _market(start)
    feed.handle_message(_frame(start_ms - 300, 71_000.0))
    feed.handle_message(_frame(start_ms + 2_000, 71_010.0))  # stream moved on without an at/after-start tick
    assert feed.snapshot(market)["price_to_beat"] is None  # no neighbouring-tick guess


def test_gap_inputs_return_price_and_beat_when_fresh():
    # start 2s ago so the "fresh" tick below is always newer than the start tick (was flaky when
    # the test ran inside the first 100 ms of a second)
    start = datetime.now(timezone.utc).replace(microsecond=0, tzinfo=None) - timedelta(seconds=2)
    start_ms = int(start.replace(tzinfo=timezone.utc).timestamp() * 1000)
    now_ms = int(time.time() * 1000)
    feed = BtcPriceFeed(Settings(btc_price_enabled=True))
    market = _market(start)
    feed.handle_message(_frame(start_ms + 100, 71_000.0))
    feed.handle_message(_frame(now_ms, 71_035.0))
    price, beat, issue = feed.gap_inputs(market)
    assert (price, beat, issue) == (71_035.0, 71_000.0, "")


def test_gap_inputs_explain_why_data_is_unusable():
    start = datetime.now(timezone.utc).replace(microsecond=0, tzinfo=None)
    market = _market(start)

    disabled = BtcPriceFeed(Settings(btc_price_enabled=False))
    assert disabled.gap_inputs(market)[:2] == (None, None)
    assert "disabled" in disabled.gap_inputs(market)[2]

    empty = BtcPriceFeed(Settings(btc_price_enabled=True))
    assert "no BTC price tick" in empty.gap_inputs(market)[2]

    stale = BtcPriceFeed(Settings(btc_price_enabled=True))
    stale.handle_message(_frame(int(time.time() * 1000) - 60_000, 71_000.0))
    assert stale.gap_inputs(market)[:2] == (None, None)
    assert "stale" in stale.gap_inputs(market)[2]

    no_beat = BtcPriceFeed(Settings(btc_price_enabled=True))
    no_beat.handle_message(_frame(int(time.time() * 1000), 71_000.0))
    started_earlier = _market(start - timedelta(seconds=120))  # window-start tick was never seen
    price, beat, issue = no_beat.gap_inputs(started_earlier)
    assert price == 71_000.0 and beat is None and "price to beat" in issue


def test_recent_ticks_are_sorted_deduplicated_and_filtered():
    feed = BtcPriceFeed(Settings())
    feed.handle_message(_frame(3_000, 71_030.0))
    feed.handle_message(_frame(1_000, 71_010.0))  # out of order, still kept for history
    feed.handle_message(_frame(2_000, 71_020.0))
    feed.handle_message(_frame(2_000, 71_021.0))  # same timestamp: latest value wins
    assert feed.recent_ticks() == [(1_000, 71_010.0), (2_000, 71_021.0), (3_000, 71_030.0)]
    assert feed.recent_ticks(since_ms=2_000) == [(2_000, 71_021.0), (3_000, 71_030.0)]
    assert feed.recent_ticks(limit=1) == [(3_000, 71_030.0)]


def test_ticks_are_saved_and_reloaded_after_a_restart(tmp_path):
    from app import clock

    path = tmp_path / "ticks.csv"
    settings = Settings(btc_tick_history_file=str(path))
    now = clock.now_ms()
    feed = BtcPriceFeed(settings)
    feed.handle_message(_frame(now - 3_000, 71_000.0))
    feed.handle_message(_frame(now - 2_000, 71_010.0))
    feed._flush_history()  # normally done every few seconds and on stop
    path.write_text(path.read_text() + "garbage line\n")  # a crash can leave a broken line

    reborn = BtcPriceFeed(settings)
    reborn._load_history()
    assert reborn.recent_ticks() == [(now - 3_000, 71_000.0), (now - 2_000, 71_010.0)]
    assert reborn.latest is None  # old ticks are history, never the current price


def test_old_saved_ticks_are_dropped(tmp_path):
    from app import clock

    path = tmp_path / "ticks.csv"
    path.write_text(f"1000,70000.0\n{clock.now_ms() - 1_000},71000.0\n")
    feed = BtcPriceFeed(Settings(btc_tick_history_file=str(path)))
    feed._load_history()
    assert [price for _, price in feed.recent_ticks()] == [71_000.0]


def test_auth_frame_carries_the_chainlink_key_only_when_set():
    creds = ("k", "s", "p")
    assert "chainlink_api_key" not in json.loads(BtcPriceFeed._auth_frame(creds))
    frame = json.loads(BtcPriceFeed._auth_frame(creds, "cl-user"))
    assert frame["chainlink_api_key"] == "cl-user"
    assert frame["auth"] == {"apiKey": "k", "secret": "s", "passphrase": "p"}


def test_chainlink_key_required_error_explains_the_fix():
    feed = BtcPriceFeed(Settings())
    feed.handle_message(json.dumps({"op": "error", "channel": "price.crypto.twap", "code": "chainlink_key_required", "status": 4010}))
    assert "CHAINLINK_API_KEY" in feed._last_error


async def test_website_history_price_is_shown_but_never_traded_on():
    market = _market(datetime.now(timezone.utc).replace(microsecond=0, tzinfo=None))
    feed = BtcPriceFeed(Settings())
    feed._opens[market.market_id] = (70_000.0, "polymarket")
    now_ms = int(time.time() * 1000)
    feed._http = _FakeHttp({"price-history": [
        {"timestamp": now_ms - 2_000, "value": 70_050.0}, {"timestamp": now_ms - 6_000, "value": 70_020.0},
    ]})
    await feed._refresh_web_price(market)

    assert feed._http.calls[-1].endswith("/api/crypto/price-history")
    snap = feed.snapshot(market)
    assert snap["price"] == 70_050.0 and snap["diff"] == 50.0 and not snap["stale"]
    assert snap["price_source"] == "polymarket-web" and "display only" in snap["last_error"]
    assert feed.gap_inputs(market)[0] is None and feed.recent_ticks() == []  # trading still sees no price

    # an old (cached) history is stale by its own timestamp
    feed._http = _FakeHttp({"price-history": [{"timestamp": now_ms - 60_000, "value": 70_050.0}]})
    await feed._refresh_web_price(market)
    assert feed.snapshot(market)["stale"]

    # the official stream wins as soon as it has a tick
    feed.handle_message(_frame(int(time.time() * 1000), 70_060.0))
    assert feed.snapshot(market)["price_source"] == "chainlink-twap60"

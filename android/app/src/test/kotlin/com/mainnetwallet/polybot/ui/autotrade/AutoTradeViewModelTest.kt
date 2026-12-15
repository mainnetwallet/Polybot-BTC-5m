package com.mainnetwallet.polybot.ui.autotrade

import com.mainnetwallet.polybot.Fixtures
import com.mainnetwallet.polybot.core.AppJson
import com.mainnetwallet.polybot.data.model.AutoTradeStatus
import com.mainnetwallet.polybot.data.net.ApiClient
import com.mainnetwallet.polybot.data.net.BotApi
import com.mainnetwallet.polybot.data.net.Endpoint
import com.mainnetwallet.polybot.data.net.HttpRequestSpec
import com.mainnetwallet.polybot.data.net.HttpResponseSpec
import com.mainnetwallet.polybot.data.net.HttpTransport
import com.mainnetwallet.polybot.data.net.PcTarget
import com.mainnetwallet.polybot.domain.AutoTradeSpec
import kotlinx.coroutines.test.runTest
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

private class FakeTransport : HttpTransport {
    val requests = mutableListOf<HttpRequestSpec>()
    var handler: (HttpRequestSpec) -> HttpResponseSpec = { error("unexpected request ${it.method} ${it.url}") }

    override suspend fun execute(request: HttpRequestSpec): HttpResponseSpec {
        requests += request
        return handler(request)
    }

    fun calls(method: String, path: String) = requests.filter { it.method == method && it.url.endsWith(path) }
}

private const val BASE = "https://pc.example.com"

class AutoTradeViewModelTest {
    private val transport = FakeTransport()
    private val endpoint = Endpoint(transport).also { it.configure(PcTarget.Direct(BASE)) }
    private val vm = AutoTradeViewModel(BotApi(ApiClient(transport, endpoint) { "secret" }))

    private fun json(name: String) = HttpResponseSpec(200, Fixtures.text(name))

    /** A PC that answers every Auto Trade read from the fixtures; [state] is what /state returns. */
    private fun serve(state: String = "autotrade_state_position.json") {
        transport.handler = { req ->
            when {
                req.url.endsWith("/api/autotrade/state") -> json(state)
                req.url.endsWith("/api/autotrade/decisions") -> json("autotrade_decisions.json")
                req.url.contains("/api/autotrade/trades") -> json("autotrade_trades.json")
                req.url.endsWith("/api/autotrade/settings") -> json("autotrade_settings.json")
                else -> error("unexpected request ${req.method} ${req.url}")
            }
        }
    }

    private fun body(req: HttpRequestSpec) = AppJson.parseToJsonElement(req.body!!).jsonObject

    @Test fun startsEmptyAndLoading() {
        assertTrue(vm.state.value.loading)
        assertNull(vm.state.value.state)
        assertTrue(transport.requests.isEmpty()) // nothing runs by itself
    }

    @Test fun refreshAllFillsTheWholePage() = runTest {
        serve()
        vm.refreshAll()
        val s = vm.state.value
        assertFalse(s.loading)
        assertNull(s.error)
        assertEquals(AutoTradeStatus.IN_POSITION, s.state!!.status)
        assertEquals(1, s.decisions.size)
        assertEquals(2, s.trades!!.history.size)
        assertNotNull(s.settings)
        assertEquals(1, transport.calls("GET", "/api/autotrade/trades?mode=paper&limit=100").size)
        assertTrue(transport.requests.all { it.headers["X-API-Key"] == "secret" })
    }

    @Test fun settingsAreReadOnlyOnce() = runTest {
        serve()
        vm.refreshAll()
        vm.refreshAll()
        assertEquals(1, transport.calls("GET", "/api/autotrade/settings").size)
    }

    @Test fun aFailedReadKeepsTheLastGoodPageAndShowsTheError() = runTest {
        serve()
        vm.refreshAll()
        transport.handler = { HttpResponseSpec(500, """{"detail":"boom"}""") }
        vm.refreshState()
        val s = vm.state.value
        assertEquals("boom", s.error)
        assertNotNull(s.state) // the last good state stays on screen
        serve()
        vm.refreshState()
        assertNull(vm.state.value.error)
    }

    @Test fun firstLoadFailureEndsLoading() = runTest {
        transport.handler = { HttpResponseSpec(401, "{}") }
        vm.refreshState()
        assertFalse(vm.state.value.loading)
        assertNull(vm.state.value.state)
        assertNotNull(vm.state.value.error)
    }

    // ---- start / stop / sell ----

    @Test fun startInPaperModeSendsNoLiveConfirmation() = runTest {
        serve("autotrade_state_stopped.json")
        vm.refreshState()
        transport.handler = { req ->
            if (req.url.endsWith("/api/autotrade/start")) json("autotrade_state_position.json")
            else if (req.url.endsWith("/api/autotrade/decisions")) json("autotrade_decisions.json")
            else error("unexpected ${req.url}")
        }
        val result = vm.start("")
        assertTrue(result.ok)
        assertEquals("Auto Trade started (paper).", result.message)
        val sent = body(transport.calls("POST", "/api/autotrade/start").single())
        assertEquals(false, sent.getValue("confirm_live").jsonPrimitive.booleanOrNull)
        assertTrue(vm.state.value.state!!.running)
    }

    @Test fun startInLiveModeSendsThePhrase() = runTest {
        val live = Fixtures.text("autotrade_state_stopped.json").replace("\"mode\": \"paper\"", "\"mode\": \"live\"")
        transport.handler = { HttpResponseSpec(200, live) }
        vm.refreshState()
        transport.requests.clear()
        transport.handler = { req ->
            if (req.url.endsWith("/api/autotrade/decisions")) json("autotrade_decisions.json")
            else HttpResponseSpec(200, live.replace("\"running\": false", "\"running\": true"))
        }
        val result = vm.start("GO LIVE")
        assertTrue(result.message, result.ok)
        val sent = body(transport.calls("POST", "/api/autotrade/start").single())
        assertEquals(true, sent.getValue("confirm_live").jsonPrimitive.booleanOrNull)
        assertEquals("GO LIVE", sent.getValue("confirmation_phrase").jsonPrimitive.content)
    }

    @Test fun serverRefusalIsReturnedAndTheStateIsKept() = runTest {
        serve("autotrade_state_stopped.json")
        vm.refreshState()
        transport.handler = { HttpResponseSpec(400, """{"detail":"Kill switch is on"}""") }
        val result = vm.start("")
        assertFalse(result.ok)
        assertEquals("Kill switch is on", result.message)
        assertFalse(vm.state.value.state!!.running)
    }

    @Test fun stopKeepsAnOpenPositionAndSaysSo() = runTest {
        serve()
        vm.refreshState()
        val rest = Fixtures.text("autotrade_state_position.json")
            .replace("\"running\": true", "\"running\": false")
            .replace("\"status\": \"IN_POSITION\"", "\"status\": \"STOPPED_POSITION_OPEN\"")
        transport.handler = { HttpResponseSpec(200, rest) }
        val result = vm.stop()
        assertTrue(result.ok)
        assertTrue(result.message.contains("still managed"))
        assertEquals(1, transport.calls("POST", "/api/autotrade/stop").size)
        assertEquals(AutoTradeStatus.STOPPED_POSITION_OPEN, vm.state.value.state!!.status)
    }

    @Test fun stopWithoutAPositionJustStops() = runTest {
        transport.handler = { HttpResponseSpec(200, Fixtures.text("autotrade_state_stopped.json")) }
        val result = vm.stop()
        assertTrue(result.ok)
        assertEquals("Auto Trade stopped. No new buys.", result.message)
    }

    @Test fun sellAllCallsItsOwnEndpointAndRefreshesTheHistory() = runTest {
        transport.handler = { req ->
            when {
                req.url.endsWith("/api/autotrade/sell-all") -> json("autotrade_state_stopped.json")
                req.url.contains("/api/autotrade/trades") -> json("autotrade_trades.json")
                else -> error("unexpected ${req.method} ${req.url}")
            }
        }
        val result = vm.sellAll()
        assertTrue(result.ok)
        assertEquals(1, transport.calls("POST", "/api/autotrade/sell-all").size)
        assertNull(vm.state.value.state!!.position)
        assertEquals(2, vm.state.value.trades!!.history.size)
        // never the strategy "Sell all" endpoint
        assertTrue(transport.requests.none { it.url.endsWith("/api/orders/sell-all") })
    }

    // ---- settings ----

    private suspend fun loadedSettings(): Map<String, String> {
        serve()
        vm.loadSettings()
        transport.requests.clear()
        return AutoTradeSpec.toDraft(vm.state.value.settings!!)
    }

    @Test fun saveSendsOnlyTheChangedFieldsAndKeepsTheServerAnswer() = runTest {
        val draft = loadedSettings() + ("sell_price" to "0.97") + ("crash_guard_enabled" to "false")
        val updated = Fixtures.text("autotrade_settings.json")
            .replace("\"sell_price\": 0.98", "\"sell_price\": 0.97")
            .replace("\"crash_guard_enabled\": true", "\"crash_guard_enabled\": false")
        transport.handler = { HttpResponseSpec(200, updated) }
        val result = vm.saveSettings(draft)
        assertTrue(result.message, result.ok)
        val request = transport.requests.single()
        assertEquals("PATCH", request.method)
        assertTrue(request.url.endsWith("/api/autotrade/settings"))
        assertEquals(setOf("sell_price", "crash_guard_enabled"), body(request).keys)
        assertEquals(0.97, (vm.state.value.settings!!.getValue("sell_price") as JsonPrimitive).content.toDouble(), 0.0)
    }

    @Test fun invalidDraftIsRefusedWithoutARequest() = runTest {
        val draft = loadedSettings() + ("max_ask" to "0.99")
        val result = vm.saveSettings(draft)
        assertFalse(result.ok)
        assertTrue(transport.requests.isEmpty())
    }

    @Test fun unchangedDraftSendsNothing() = runTest {
        val draft = loadedSettings()
        val result = vm.saveSettings(draft)
        assertTrue(result.ok)
        assertEquals("Nothing changed.", result.message)
        assertTrue(transport.requests.isEmpty())
    }

    @Test fun savingBeforeTheSettingsAreLoadedIsRefused() = runTest {
        val result = vm.saveSettings(AutoTradeSpec.toDraft(AutoTradeSpec.defaults))
        assertFalse(result.ok)
        assertTrue(transport.requests.isEmpty())
    }

    @Test fun serverValidationErrorIsShown() = runTest {
        val draft = loadedSettings() + ("trade_amount_usdc" to "5")
        transport.handler = { HttpResponseSpec(400, """{"detail":"max_ask must be below sell_price"}""") }
        val result = vm.saveSettings(draft)
        assertFalse(result.ok)
        assertEquals("max_ask must be below sell_price", result.message)
    }

    @Test fun resetAsksTheServerAndTakesItsValues() = runTest {
        transport.handler = { HttpResponseSpec(200, Fixtures.text("autotrade_settings.json")) }
        val result = vm.resetSettings()
        assertTrue(result.ok)
        assertEquals(1, transport.calls("POST", "/api/autotrade/settings/reset").size)
        assertNotNull(vm.state.value.settings)
    }

    @Test fun autoTradeNeverCallsTheMainBotEndpoints() = runTest {
        serve()
        vm.refreshAll()
        transport.handler = { HttpResponseSpec(200, Fixtures.text("autotrade_state_stopped.json")) }
        vm.start("")
        vm.stop()
        vm.sellAll()
        assertTrue(transport.requests.none { it.url.contains("/api/bot/") || it.url.contains("/api/orders/") })
    }
}

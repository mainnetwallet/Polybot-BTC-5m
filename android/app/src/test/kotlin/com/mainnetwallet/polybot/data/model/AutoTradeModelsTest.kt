package com.mainnetwallet.polybot.data.model

import com.mainnetwallet.polybot.Fixtures
import com.mainnetwallet.polybot.core.AppJson
import kotlinx.serialization.builtins.ListSerializer
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** The fixtures are real output of the /api/autotrade endpoints (backend/tests/test_autotrade_api.py harness, paper mode). */
class AutoTradeModelsTest {
    private fun state(name: String) = AppJson.decodeFromString(AutoTradeState.serializer(), Fixtures.text(name))

    @Test fun stoppedStateParses() {
        val s = state("autotrade_state_stopped.json")
        assertFalse(s.running)
        assertEquals(AutoTradeStatus.STOPPED, s.status)
        assertEquals(Modes.PAPER, s.mode)
        assertNull(s.position)
        assertEquals(100, s.windowSeconds)
        assertEquals(0.94, s.maxAsk, 0.0)
        assertEquals(0.9, s.nextMinAsk, 0.0)
        assertEquals(setOf("UP", "DOWN"), s.quotes.keys)
        assertTrue(s.guards.isEmpty())
    }

    @Test fun positionStateParsesWithGuards() {
        val s = state("autotrade_state_position.json")
        assertTrue(s.running)
        assertEquals(AutoTradeStatus.IN_POSITION, s.status)
        assertEquals("OK_BUY", s.reason)
        assertEquals("UP", s.side)
        assertTrue(s.inWindow)
        assertEquals(1, s.cycle)
        assertEquals(1, s.entries)
        val p = s.position
        assertNotNull(p)
        assertEquals("UP", p!!.side)
        assertEquals(0.91, p.entryPrice, 0.0)
        assertEquals(0.98, p.target, 0.0)
        assertEquals(0.9, p.bid!!, 0.0)
        assertFalse(p.pending)
        assertEquals(0.91, s.quotes.getValue("UP").ask!!, 0.0)
        val up = s.guards.getValue("UP")
        assertEquals(1.0, up.er, 0.0)
        assertEquals(0.0, up.path, 0.0) // the server sends the integer 0
        assertNull(up.z)
        assertNull(up.sigmaRatio)
        assertTrue(up.vetoes.isEmpty())
        assertEquals("ASK_BELOW_MIN", s.guards.getValue("DOWN").reason)
    }

    @Test fun decisionsParse() {
        val rows = AppJson.decodeFromString(
            ListSerializer(AutoTradeDecision.serializer()),
            Fixtures.text("autotrade_decisions.json"),
        )
        assertEquals(1, rows.size)
        assertEquals("OK_BUY", rows[0].reason)
        assertEquals("UP", rows[0].side)
        assertEquals(0.91, rows[0].ask!!, 0.0)
    }

    @Test fun tradesParse() {
        val t = AppJson.decodeFromString(AutoTradeTrades.serializer(), Fixtures.text("autotrade_trades.json"))
        assertEquals(listOf("SELL", "BUY"), t.history.map { it.action })
        assertEquals("LOSS", t.history[0].result)
        assertNull(t.history[1].result)
        assertNull(t.history[1].pnl)
        assertEquals(1, t.allTime.trades)
        assertEquals(1, t.allTime.closed)
        assertEquals(0.0, t.today.winRate!!, 0.0)
        assertEquals(1, t.markets.single().cycles)
    }

    @Test fun snapshotCarriesTheCompactObject() {
        val s = AppJson.decodeFromString(Snapshot.serializer(), Fixtures.text("state_autotrade.json"))
        val a = s.autotrade
        assertNotNull(a)
        assertEquals(AutoTradeStatus.STOPPED_POSITION_OPEN, a!!.status)
        assertFalse(a.running)
        assertNotNull(a.position)
        assertTrue(a.quotes.isEmpty()) // the WebSocket object has no quotes or guards
    }

    @Test fun oldBackendWithoutAutoTradeStillParses() {
        val s = AppJson.decodeFromString(Snapshot.serializer(), Fixtures.text("state_idle.json"))
        assertNull(s.autotrade)
    }

    @Test fun unknownFieldsAndNullsAreTolerated() {
        val s = AppJson.decodeFromString(
            AutoTradeState.serializer(),
            """{"running":true,"status":"BLOCKED","reason":null,"window_seconds":null,"future_field":1}""",
        )
        assertTrue(s.running)
        assertEquals(100, s.windowSeconds)
        assertNull(s.reason)
    }
}

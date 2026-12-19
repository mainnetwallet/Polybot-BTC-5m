package com.mainnetwallet.polybot.domain

import com.mainnetwallet.polybot.Fixtures
import com.mainnetwallet.polybot.core.AppJson
import com.mainnetwallet.polybot.data.model.AutoTradeStatus
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.jsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class AutoTradeLogicTest {
    private fun base(): Map<String, String> = AutoTradeSpec.toDraft(AutoTradeSpec.defaults)
    private fun with(vararg changes: Pair<String, String>): Map<String, String> = base() + changes

    // ---- texts and status chip ----

    @Test fun everyDecisionReasonOfTheSpecHasPlainWords() {
        val reasons = listOf(
            "AUTOTRADE_STOPPED", "KILL_SWITCH", "BUY_GUARD_OFF", "DAILY_LIMIT", "STALE_BOOK", "OUTSIDE_WINDOW",
            "SLOT_BUSY", "ASK_BELOW_MIN", "ASK_ABOVE_MAX", "CRASH_GUARD", "FLIP_GUARD", "CHOP_GUARD", "JUMP_GUARD",
            "SPREAD_TOO_WIDE", "Z_TOO_LOW", "VOL_SPIKE", "NO_BTC_DATA", "WAITING_CALM", "NO_HISTORY",
            "BOTH_SIDES_QUALIFY", "GAP_TOO_SMALL", "GAP_TREND_AGAINST", "MAX_ENTRIES", "OK_BUY",
        )
        reasons.forEach { assertTrue(it, AutoTradeReasonText.containsKey(it)) }
    }

    @Test fun reasonTextFallsBackToReadableWords() {
        assertEquals("Ask is above the maximum price", autoTradeReasonText("ASK_ABOVE_MAX"))
        assertEquals("some new reason", autoTradeReasonText("SOME_NEW_REASON"))
        assertEquals("—", autoTradeReasonText(null))
        assertEquals("—", autoTradeReasonText(""))
    }

    @Test fun statusChip() {
        assertEquals(AutoTradeStatusView("Stopped", Tone.Neutral), autoTradeStatusView(AutoTradeStatus.STOPPED, null))
        assertEquals(
            AutoTradeStatusView("Stopped - 1 position still open", Tone.Warn),
            autoTradeStatusView(AutoTradeStatus.STOPPED_POSITION_OPEN, null),
        )
        assertEquals(Tone.Up, autoTradeStatusView(AutoTradeStatus.IN_POSITION, null).tone)
        assertEquals("Waiting for window", autoTradeStatusView(AutoTradeStatus.WAITING_FOR_WINDOW, null).label)
        assertEquals("Armed", autoTradeStatusView(AutoTradeStatus.ARMED, "OK_BUY").label)
        assertEquals(
            "Blocked: Price is jumping up and down",
            autoTradeStatusView(AutoTradeStatus.BLOCKED, "CHOP_GUARD").label,
        )
        assertEquals("Stopped", autoTradeStatusView("something new", null).label)
        assertEquals("Stopped", autoTradeStatusView(null, null).label)
    }

    @Test fun sellIsOfferedOnlyWithAPosition() {
        assertTrue(autoTradeHasPosition(AutoTradeStatus.IN_POSITION))
        assertTrue(autoTradeHasPosition(AutoTradeStatus.STOPPED_POSITION_OPEN))
        assertFalse(autoTradeHasPosition(AutoTradeStatus.ARMED))
        assertFalse(autoTradeHasPosition(AutoTradeStatus.STOPPED))
    }

    @Test fun windowProgress() {
        assertEquals(0f, autoTradeWindowProgress(null, 100), 0f)
        assertEquals(0f, autoTradeWindowProgress(150.0, 100), 0f) // window not open yet
        assertEquals(0.5f, autoTradeWindowProgress(50.0, 100), 0.0001f)
        assertEquals(1f, autoTradeWindowProgress(0.0, 100), 0f)
        assertEquals(0f, autoTradeWindowProgress(10.0, 0), 0f)
    }

    // ---- settings spec ----

    @Test fun defaultsMatchTheServerSettingsAndPassValidation() {
        val server = AppJson.parseToJsonElement(Fixtures.text("autotrade_settings.json")).jsonObject
        assertEquals(server.keys, AutoTradeSpec.defaults.keys)
        assertEquals(server.keys, AutoTradeSpec.allFields.map { it.key }.toSet())
        server.forEach { (key, value) ->
            val mine = AutoTradeSpec.defaults.getValue(key) as JsonPrimitive
            val theirs = value as JsonPrimitive
            if (theirs.booleanOrNull != null) assertEquals(key, theirs.booleanOrNull, mine.booleanOrNull)
            else assertEquals(key, theirs.content.toDouble(), mine.content.toDouble(), 0.0)
        }
        assertTrue(AutoTradeSpec.validate(base()).isEmpty())
    }

    @Test fun numbersShowWithoutTrailingZero() {
        assertEquals("2", AutoTradeSpec.numText(2.0))
        assertEquals("0.9", AutoTradeSpec.numText(0.9))
        assertEquals("100", AutoTradeSpec.numText(100.0))
        val draft = AutoTradeSpec.toDraft(AutoTradeSpec.defaults)
        assertEquals("100", draft["window_seconds"])
        assertEquals("0.87", draft["reentry_min_ask"])
        assertEquals("true", draft["crash_guard_enabled"])
    }

    @Test fun fieldRanges() {
        assertEquals("Enter a number", AutoTradeSpec.validate(with("max_ask" to "abc"))["max_ask"])
        assertEquals("Enter a number", AutoTradeSpec.validate(with("max_ask" to ""))["max_ask"])
        assertEquals("Whole number", AutoTradeSpec.validate(with("window_seconds" to "99.5"))["window_seconds"])
        assertEquals("At least 1", AutoTradeSpec.validate(with("window_seconds" to "0"))["window_seconds"])
        assertEquals("At most 300", AutoTradeSpec.validate(with("window_seconds" to "301"))["window_seconds"])
        assertEquals("At most 0.99", AutoTradeSpec.validate(with("sell_price" to "1"))["sell_price"])
        assertEquals("At most 0.98", AutoTradeSpec.validate(with("max_ask" to "0.99"))["max_ask"])
        assertEquals("At least 0", AutoTradeSpec.validate(with("stop_loss_pct" to "-1"))["stop_loss_pct"])
        assertTrue(AutoTradeSpec.validate(with("max_ask" to " 0.95 ")).isEmpty()) // trimmed, 0.95 < sell 0.98
    }

    @Test fun priceBandsMustStayOrdered() {
        // first entry and re-entry minimum below max ask, max ask below the sell price (spec: validate both sides)
        assertEquals("Must be below max ask", AutoTradeSpec.validate(with("entry_min_ask" to "0.95"))["entry_min_ask"])
        assertEquals("Must be below max ask", AutoTradeSpec.validate(with("reentry_min_ask" to "0.94"))["reentry_min_ask"])
        assertTrue(AutoTradeSpec.validate(with("reentry_min_ask" to "0.939")).isEmpty())
        val sell = AutoTradeSpec.validate(with("sell_price" to "0.94"))
        assertEquals("Must be below the sell price", sell["max_ask"])
        assertEquals("Must be below the window", AutoTradeSpec.validate(with("min_seconds_left" to "100"))["min_seconds_left"])
        assertEquals(
            "Must be below the long window",
            AutoTradeSpec.validate(with("vol_short_seconds" to "120"))["vol_short_seconds"],
        )
    }

    @Test fun aFieldErrorIsNotReplacedByACrossFieldOne() {
        val errors = AutoTradeSpec.validate(with("entry_min_ask" to "0.999"))
        assertEquals("At most 0.98", errors["entry_min_ask"])
        assertEquals(1, errors.size)
    }

    @Test fun diffSendsOnlyChangedFields() {
        val saved = AutoTradeSpec.defaults
        assertTrue(AutoTradeSpec.diff(base(), saved).isEmpty())
        val changes = AutoTradeSpec.diff(
            with("trade_amount_usdc" to "3", "window_seconds" to "90", "crash_guard_enabled" to "false"),
            saved,
        )
        assertEquals(setOf("trade_amount_usdc", "window_seconds", "crash_guard_enabled"), changes.keys)
        assertEquals("3.0", (changes.getValue("trade_amount_usdc") as JsonPrimitive).content)
        assertEquals("90", (changes.getValue("window_seconds") as JsonPrimitive).content) // an int, not 90.0
        assertEquals(false, (changes.getValue("crash_guard_enabled") as JsonPrimitive).booleanOrNull)
    }

    @Test fun diffIgnoresEqualNumbersWrittenDifferently() {
        // "2.0" and "2" and "2.00" are the same number as the saved 2
        assertTrue(AutoTradeSpec.diff(with("trade_amount_usdc" to "1.00"), AutoTradeSpec.defaults).isEmpty())
        assertNull(AutoTradeSpec.diff(with("trade_amount_usdc" to ""), AutoTradeSpec.defaults)["trade_amount_usdc"])
    }
}

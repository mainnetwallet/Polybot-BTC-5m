package com.mainnetwallet.polybot.ui

import com.mainnetwallet.polybot.core.AppJson
import com.mainnetwallet.polybot.data.model.DirectionHint
import com.mainnetwallet.polybot.ui.overview.hintEdgeText
import com.mainnetwallet.polybot.ui.overview.hintGapText
import com.mainnetwallet.polybot.ui.overview.hintHeadline
import com.mainnetwallet.polybot.ui.overview.hintLeanEdge
import com.mainnetwallet.polybot.ui.overview.hintPct
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class TapHintTest {
    private val up = DirectionHint(
        available = true, lean = "UP", strength = "lean", pUp = 0.72, pDown = 0.28, pLean = 0.72,
        gap = 38.4, secondsLeft = 40.0, edgeUp = 0.043, edgeDown = -0.1, bestSide = "UP", bestEdge = 0.043,
    )

    @Test fun headlineAlwaysNamesTheSideAndItsPercent() {
        assertEquals("Lean UP 72%", hintHeadline(up))
        assertEquals("Lean DOWN 70%", hintHeadline(up.copy(lean = "DOWN", pLean = 0.70)))
        assertEquals("Strong DOWN 91%", hintHeadline(up.copy(lean = "DOWN", strength = "strong", pLean = 0.91)))
        // under 65% it is a weak call, but still a call: never just "toss-up"
        assertEquals("Slight DOWN 64%", hintHeadline(up.copy(lean = "DOWN", strength = "toss-up", pLean = 0.64)))
        assertEquals("Slight UP 54%", hintHeadline(up.copy(strength = "toss-up", pLean = 0.54)))
    }

    @Test fun edgeIsInSignedCents() {
        assertEquals("+4\u00A2", hintEdgeText(0.043))
        assertEquals("-12\u00A2", hintEdgeText(-0.12))
        assertEquals("0\u00A2", hintEdgeText(0.0))
        assertEquals("\u2014", hintEdgeText(null))
    }

    @Test fun gapIsInSignedWholeDollars() {
        assertEquals("+$38", hintGapText(38.4))
        assertEquals("-$12", hintGapText(-12.0))
        assertEquals("\u2014", hintGapText(null))
    }

    @Test fun percentHandlesMissingValues() {
        assertEquals("72%", hintPct(0.723))
        assertEquals("\u2014", hintPct(null))
    }

    @Test fun leanEdgeIsTheEdgeOfTheLeaningSide() {
        assertEquals(0.043, hintLeanEdge(up)!!, 1e-9)
        assertEquals(-0.1, hintLeanEdge(up.copy(lean = "DOWN"))!!, 1e-9)
        assertNull(hintLeanEdge(up.copy(edgeUp = null)))
    }

    @Test fun backendPayloadParses() {
        val json = """{"available":true,"lean":"UP","strength":"lean","p_up":0.72,"p_down":0.28,"p_lean":0.72,
            "gap":38.4,"sigma":2.1,"seconds_left":40.0,"edge_up":0.043,"edge_down":null,"best_side":"UP","best_edge":0.043,"extra":"ignored"}"""
        val h = AppJson.decodeFromString(DirectionHint.serializer(), json)
        assertTrue(h.available)
        assertEquals("UP", h.lean)
        assertEquals(0.72, h.pLean!!, 1e-9)
        assertEquals(38.4, h.gap!!, 1e-9)
        assertEquals(0.043, h.edgeUp!!, 1e-9)
        assertNull(h.edgeDown)
        assertEquals("UP", h.bestSide)
        assertEquals(0.043, h.bestEdge!!, 1e-9)
    }

    @Test fun unavailablePayloadParses() {
        val h = AppJson.decodeFromString(DirectionHint.serializer(), """{"available":false,"reason":"collecting BTC history"}""")
        assertFalse(h.available)
        assertEquals("collecting BTC history", h.reason)
        assertNull(h.lean)
    }
}

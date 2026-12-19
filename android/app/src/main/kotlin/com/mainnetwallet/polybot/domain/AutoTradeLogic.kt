package com.mainnetwallet.polybot.domain

import com.mainnetwallet.polybot.data.model.AutoTradeStatus
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull

// Pure Auto Trade logic (no Android, no network): decision texts, the status chip, the settings form spec with its
// validation and diff. Mirrors frontend/src/lib/autotrade.ts, which mirrors backend/app/autotrade/config.py.

/** Plain-words explanation of every decision reason (the feed and the status chip use these). */
val AutoTradeReasonText: Map<String, String> = mapOf(
    "AUTOTRADE_STOPPED" to "Auto Trade is stopped",
    "KILL_SWITCH" to "Kill switch is on",
    "BUY_GUARD_OFF" to "Buy guard (BTC volatility) is blocking buys",
    "DAILY_LIMIT" to "Daily loss limit reached",
    "STALE_BOOK" to "Order book data is stale",
    "OUTSIDE_WINDOW" to "Outside the entry window",
    "SLOT_BUSY" to "A position is already open",
    "ASK_BELOW_MIN" to "Ask is below the entry minimum",
    "ASK_ABOVE_MAX" to "Ask is above the maximum price",
    "CRASH_GUARD" to "Price fell suddenly, waiting",
    "FLIP_GUARD" to "Market just flipped, waiting",
    "CHOP_GUARD" to "Price is jumping up and down",
    "JUMP_GUARD" to "A sudden price jump was detected",
    "SPREAD_TOO_WIDE" to "Bid/ask spread is too wide",
    "Z_TOO_LOW" to "BTC is too close to the price to beat",
    "VOL_SPIKE" to "BTC volatility just spiked",
    "NO_BTC_DATA" to "No BTC data yet",
    "WAITING_CALM" to "Waiting for the price to calm down",
    "NO_HISTORY" to "Collecting price history",
    "BOTH_SIDES_QUALIFY" to "Both sides qualify, book looks unstable",
    "GAP_TOO_SMALL" to "BTC gap is below the minimum",
    "GAP_TREND_AGAINST" to "BTC gap is moving against this side",
    "MAX_ENTRIES" to "Max entries for this market reached",
    "OK_BUY" to "All rules match, buying",
    "TAKE_PROFIT" to "Sell price reached",
    "STOP_LOSS" to "Stop loss",
)

fun autoTradeReasonText(reason: String?): String {
    if (reason.isNullOrBlank()) return "—"
    return AutoTradeReasonText[reason] ?: reason.replace('_', ' ').lowercase()
}

/** What the status chip of the page shows. */
data class AutoTradeStatusView(val label: String, val tone: Tone)

fun autoTradeStatusView(status: String?, reason: String?): AutoTradeStatusView = when (status) {
    AutoTradeStatus.STOPPED_POSITION_OPEN -> AutoTradeStatusView("Stopped - 1 position still open", Tone.Warn)
    AutoTradeStatus.IN_POSITION -> AutoTradeStatusView("In position", Tone.Up)
    AutoTradeStatus.WAITING_FOR_WINDOW -> AutoTradeStatusView("Waiting for window", Tone.Info)
    AutoTradeStatus.ARMED -> AutoTradeStatusView("Armed", Tone.Up)
    AutoTradeStatus.BLOCKED -> AutoTradeStatusView("Blocked: " + autoTradeReasonText(reason), Tone.Warn)
    else -> AutoTradeStatusView("Stopped", Tone.Neutral)
}

/** True when the page should offer a Sell button (a position is open, running or not). */
fun autoTradeHasPosition(status: String?): Boolean =
    status == AutoTradeStatus.IN_POSITION || status == AutoTradeStatus.STOPPED_POSITION_OPEN

/** Where the window progress bar stands, 0..1: 0 when the window is not open yet, 1 at expiry. */
fun autoTradeWindowProgress(secondsLeft: Double?, windowSeconds: Int): Float {
    if (secondsLeft == null || windowSeconds <= 0) return 0f
    val done = (windowSeconds - secondsLeft) / windowSeconds
    return done.coerceIn(0.0, 1.0).toFloat()
}

/** The Auto Trade settings form: field definitions, drafts, validation and the PATCH diff. */
object AutoTradeSpec {
    enum class Kind { Int, Num, Bool }

    data class Field(
        val key: String,
        val label: String,
        val hint: String,
        val kind: Kind,
        val min: Double? = null,
        val max: Double? = null,
    )

    data class Group(val id: String, val title: String, val note: String?, val fields: List<Field>)

    private fun int(key: String, label: String, hint: String, min: Double, max: Double) =
        Field(key, label, hint, Kind.Int, min, max)

    private fun num(key: String, label: String, hint: String, min: Double, max: Double) =
        Field(key, label, hint, Kind.Num, min, max)

    private fun flag(key: String) = Field(key, "Enabled", "", Kind.Bool)

    val groups: List<Group> = listOf(
        Group(
            "entry", "Entry", "Prices are USDC per share: 0.90 = 90 cents.",
            listOf(
                int("window_seconds", "Window (seconds left)", "Buys only in the last N seconds of a market", 1.0, 300.0),
                int("min_seconds_left", "Stop buying at (seconds left)", "No entries below this many seconds left", 0.0, 299.0),
                num("entry_min_ask", "First entry min ask", "Lowest ask for the first buy of a market", 0.01, 0.98),
                num("reentry_min_ask", "Re-entry min ask", "Lowest ask for every buy after a completed sell", 0.01, 0.98),
                num("max_ask", "Max ask", "Never buy above this price (inclusive)", 0.02, 0.98),
                num("trade_amount_usdc", "Trade size (USDC)", "Spent per buy", 0.01, 100000.0),
                int("max_entries_per_market", "Max entries per market", "0 = unlimited sequential buys", 0.0, 1000.0),
                num("min_gap_usd", "Min BTC gap (USD)", "0 = off. BTC must be this far beyond the price to beat", 0.0, 1_000_000.0),
                num("min_history_seconds", "Min history (seconds)", "No buy until this much price history is collected", 0.0, 120.0),
            ),
        ),
        Group(
            "gaptrend", "Gap trend guard", "Blocks UP if the falling BTC gap would drop below the minimum gap before the end (DOWN: rising).",
            listOf(
                flag("gap_trend_guard_enabled"),
                num("gap_trend_lookback_seconds", "Lookback (s)", "Gap slope is fitted over this many seconds", 0.1, 120.0),
                num("gap_trend_min_move_usd", "Min move (USD)", "Adverse moves up to this size (per lookback) are ignored as noise", 0.0, 1_000_000.0),
            ),
        ),
        Group(
            "exit", "Exit", null,
            listOf(
                num("sell_price", "Sell price", "Sell when the best bid reaches this", 0.03, 0.99),
                num("stop_loss_pct", "Stop loss (%)", "0 = off. Sell when the bid is this far below cost", 0.0, 99.0),
            ),
        ),
        Group(
            "crash", "Crash guard", "Blocks a side whose price fell suddenly.",
            listOf(
                flag("crash_guard_enabled"),
                num("crash_lookback_seconds", "Lookback (s)", "Compare with the highest ask in this period", 0.1, 120.0),
                num("crash_drop", "Drop", "Fall that trips the guard", 0.01, 1.0),
                num("crash_cooldown_seconds", "Cooldown (s)", "Side stays blocked this long", 0.0, 300.0),
            ),
        ),
        Group(
            "flip", "Flip guard", "Blocks both sides when the market just turned over.",
            listOf(
                flag("flip_guard_enabled"),
                num("flip_lookback_seconds", "Lookback (s)", "", 0.1, 120.0),
                num("flip_other_side_min", "Other side was at least", "Ask of the other side that counts as a flip", 0.501, 0.999),
                num("flip_cooldown_seconds", "Cooldown (s)", "", 0.0, 300.0),
            ),
        ),
        Group(
            "chop", "Chop guard & stability", "Skips buys while the price zig-zags, resumes when calm.",
            listOf(
                flag("chop_guard_enabled"),
                num("chop_window_seconds", "Window (s)", "", 0.1, 120.0),
                num("chop_min_move", "Swing size", "Reversal that counts as a swing", 0.001, 1.0),
                int("chop_max_swings", "Max swings", "", 1.0, 100.0),
                num("chop_min_path", "Min path", "Total price travel before efficiency matters", 0.001, 10.0),
                num("chop_max_er", "Max efficiency ratio", "Below this with enough path = chop", 0.0, 1.0),
                num("calm_seconds", "Calm period (s)", "Stable time needed after a veto", 0.0, 60.0),
                num("calm_range", "Calm range", "Largest ask range that counts as calm", 0.0, 1.0),
                num("max_spread", "Max spread", "0 = off", 0.0, 1.0),
            ),
        ),
        Group(
            "jump", "Jump guard", "Catches smaller sudden drops (move relative to recent noise).",
            listOf(
                flag("jump_guard_enabled"),
                num("jump_lookback_seconds", "Lookback (s)", "", 0.1, 60.0),
                num("jump_min_move", "Min move", "", 0.001, 1.0),
                num("jump_z", "Times normal noise", "", 0.0, 100.0),
            ),
        ),
        Group(
            "btc", "BTC confirmation", "Judges flip risk from BTC itself (Chainlink gap vs. volatility).",
            listOf(
                num("min_z", "Min z-score", "0 = off. 1.3 is about 90% model probability", 0.0, 10.0),
                num("vol_short_seconds", "Short volatility window (s)", "", 5.0, 600.0),
                num("vol_long_seconds", "Long volatility window (s)", "", 10.0, 600.0),
                num("vol_spike_ratio", "Volatility spike ratio", "0 = off", 0.0, 100.0),
            ),
        ),
        Group(
            "risk", "Risk", null,
            listOf(
                num("max_daily_loss", "Max daily loss (USDC)", "0 = only the global limits apply", 0.0, 1_000_000.0),
                num("daily_profit_target", "Daily profit target (USDC)", "Auto Trade turns off when reached. 0 = only the global limits apply", 0.0, 1_000_000.0),
            ),
        ),
    )

    val allFields: List<Field> = groups.flatMap { it.fields }

    /** Same defaults as backend/app/autotrade/config.py (a display fallback; "Reset to defaults" asks the server). */
    val defaults: Map<String, JsonElement> = mapOf(
        "window_seconds" to JsonPrimitive(100),
        "min_seconds_left" to JsonPrimitive(0),
        "entry_min_ask" to JsonPrimitive(0.9),
        "reentry_min_ask" to JsonPrimitive(0.87),
        "max_ask" to JsonPrimitive(0.94),
        "sell_price" to JsonPrimitive(0.98),
        "trade_amount_usdc" to JsonPrimitive(2.0),
        "stop_loss_pct" to JsonPrimitive(15.0),
        "max_entries_per_market" to JsonPrimitive(0),
        "max_daily_loss" to JsonPrimitive(1.0),
        "daily_profit_target" to JsonPrimitive(0.0),
        "min_gap_usd" to JsonPrimitive(30.0),
        "min_history_seconds" to JsonPrimitive(2.0),
        "gap_trend_guard_enabled" to JsonPrimitive(true),
        "gap_trend_lookback_seconds" to JsonPrimitive(5.0),
        "gap_trend_min_move_usd" to JsonPrimitive(2.0),
        "crash_guard_enabled" to JsonPrimitive(true),
        "crash_lookback_seconds" to JsonPrimitive(5.0),
        "crash_drop" to JsonPrimitive(0.1),
        "crash_cooldown_seconds" to JsonPrimitive(10.0),
        "flip_guard_enabled" to JsonPrimitive(true),
        "flip_lookback_seconds" to JsonPrimitive(30.0),
        "flip_other_side_min" to JsonPrimitive(0.8),
        "flip_cooldown_seconds" to JsonPrimitive(15.0),
        "chop_guard_enabled" to JsonPrimitive(true),
        "chop_window_seconds" to JsonPrimitive(10.0),
        "chop_min_move" to JsonPrimitive(0.02),
        "chop_max_swings" to JsonPrimitive(3),
        "chop_min_path" to JsonPrimitive(0.08),
        "chop_max_er" to JsonPrimitive(0.25),
        "calm_seconds" to JsonPrimitive(3.0),
        "calm_range" to JsonPrimitive(0.02),
        "max_spread" to JsonPrimitive(0.05),
        "min_z" to JsonPrimitive(0.4),
        "vol_short_seconds" to JsonPrimitive(20.0),
        "vol_long_seconds" to JsonPrimitive(120.0),
        "vol_spike_ratio" to JsonPrimitive(2.0),
        "jump_guard_enabled" to JsonPrimitive(true),
        "jump_lookback_seconds" to JsonPrimitive(3.0),
        "jump_min_move" to JsonPrimitive(0.05),
        "jump_z" to JsonPrimitive(6.0),
    )

    /** "2.0" -> "2", "0.9" -> "0.9": the text a number field starts with. */
    fun numText(value: Double): String =
        if (value == Math.rint(value) && Math.abs(value) < 1e15) value.toLong().toString() else value.toString()

    /** Text of a field while it is edited: numbers as plain text, switches as "true" / "false". */
    fun toDraft(settings: Map<String, JsonElement>): Map<String, String> {
        val draft = HashMap<String, String>()
        for (f in allFields) {
            val p = settings[f.key] as? JsonPrimitive
            draft[f.key] = when {
                p == null -> ""
                f.kind == Kind.Bool -> (p.booleanOrNull ?: false).toString()
                else -> p.content.toDoubleOrNull()?.let { numText(it) } ?: p.content
            }
        }
        return draft
    }

    private fun parse(raw: String?): Double? {
        val n = raw?.trim()?.toDoubleOrNull() ?: return null
        return if (n.isNaN() || n.isInfinite()) null else n
    }

    /** Field and cross-field validation, same rules as the server. Returns key -> message (empty = valid). */
    fun validate(draft: Map<String, String>): Map<String, String> {
        val errors = LinkedHashMap<String, String>()
        val num = HashMap<String, Double>()
        for (f in allFields) {
            if (f.kind == Kind.Bool) continue
            val n = parse(draft[f.key])
            if (n == null) {
                errors[f.key] = "Enter a number"
                continue
            }
            if (f.kind == Kind.Int && n != Math.rint(n)) {
                errors[f.key] = "Whole number"
                continue
            }
            val min = f.min
            val max = f.max
            if (min != null && n < min) errors[f.key] = "At least " + numText(min)
            else if (max != null && n > max) errors[f.key] = "At most " + numText(max)
            else num[f.key] = n
        }
        fun both(a: String, b: String): Boolean = num.containsKey(a) && num.containsKey(b)
        if (both("entry_min_ask", "max_ask") && num.getValue("entry_min_ask") >= num.getValue("max_ask")) {
            errors.putIfAbsent("entry_min_ask", "Must be below max ask")
        }
        if (both("reentry_min_ask", "max_ask") && num.getValue("reentry_min_ask") >= num.getValue("max_ask")) {
            errors.putIfAbsent("reentry_min_ask", "Must be below max ask")
        }
        if (both("max_ask", "sell_price") && num.getValue("max_ask") >= num.getValue("sell_price")) {
            errors.putIfAbsent("max_ask", "Must be below the sell price")
        }
        if (both("min_seconds_left", "window_seconds") &&
            num.getValue("min_seconds_left") >= num.getValue("window_seconds")
        ) {
            errors.putIfAbsent("min_seconds_left", "Must be below the window")
        }
        if (both("vol_short_seconds", "vol_long_seconds") &&
            num.getValue("vol_short_seconds") >= num.getValue("vol_long_seconds")
        ) {
            errors.putIfAbsent("vol_short_seconds", "Must be below the long window")
        }
        return errors
    }

    /** Only the fields that differ from the saved settings (keeps the PATCH small). */
    fun diff(draft: Map<String, String>, saved: Map<String, JsonElement>): Map<String, JsonElement> {
        val out = LinkedHashMap<String, JsonElement>()
        for (f in allFields) {
            val old = saved[f.key] as? JsonPrimitive
            if (f.kind == Kind.Bool) {
                val now = draft[f.key] == "true"
                if (now != (old?.booleanOrNull ?: false)) out[f.key] = JsonPrimitive(now)
            } else {
                val n = parse(draft[f.key]) ?: continue
                if (n != old?.content?.toDoubleOrNull()) {
                    out[f.key] = if (f.kind == Kind.Int) JsonPrimitive(n.toLong()) else JsonPrimitive(n)
                }
            }
        }
        return out
    }
}

package com.mainnetwallet.polybot.data.model

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable

// Mirrors the AutoTrade* types of frontend/src/api/types.ts (backend/app/autotrade/views.py).
// Every field has a default so an older or newer backend never breaks parsing.

object AutoTradeStatus {
    const val STOPPED = "STOPPED"
    const val STOPPED_POSITION_OPEN = "STOPPED_POSITION_OPEN"
    const val WAITING_FOR_WINDOW = "WAITING_FOR_WINDOW"
    const val ARMED = "ARMED"
    const val IN_POSITION = "IN_POSITION"
    const val BLOCKED = "BLOCKED"
}

@Serializable
data class AutoTradePosition(
    val side: String = "",
    val shares: Double = 0.0,
    @SerialName("entry_price") val entryPrice: Double = 0.0,
    val bid: Double? = null,
    val pnl: Double? = null,
    val target: Double = 0.0,
    val pending: Boolean = false,
)

@Serializable
data class AutoTradeQuote(
    val ask: Double? = null,
    val bid: Double? = null,
)

/** Live numbers of the guards of one side (the guard panel). */
@Serializable
data class AutoTradeSideMetrics(
    val ask: Double? = null,
    val bid: Double? = null,
    val spread: Double? = null,
    val path: Double = 0.0,
    val er: Double = 1.0,
    val swings: Int = 0,
    val z: Double? = null,
    @SerialName("z_gap_needed") val zGapNeeded: Double? = null,
    val gap: Double? = null,
    @SerialName("gap_trend") val gapTrend: Double? = null,
    @SerialName("sigma_ratio") val sigmaRatio: Double? = null,
    @SerialName("crash_blocked_s") val crashBlockedS: Double = 0.0,
    @SerialName("jump_blocked_s") val jumpBlockedS: Double = 0.0,
    @SerialName("flip_blocked_s") val flipBlockedS: Double = 0.0,
    @SerialName("history_s") val historyS: Double = 0.0,
    val vetoes: List<String> = emptyList(),
    val reason: String = "",
)

/**
 * `GET /api/autotrade/state`, and (without [quotes] and [guards]) the compact `autotrade` object of the
 * WebSocket snapshot. Keys of [quotes] and [guards] are "UP" and "DOWN".
 */
@Serializable
data class AutoTradeState(
    val running: Boolean = false,
    val mode: String = Modes.PAPER,
    val status: String = AutoTradeStatus.STOPPED,
    val reason: String? = null,
    val side: String? = null,
    @SerialName("market_id") val marketId: String? = null,
    @SerialName("seconds_left") val secondsLeft: Double? = null,
    @SerialName("window_seconds") val windowSeconds: Int = 100,
    @SerialName("in_window") val inWindow: Boolean = false,
    @SerialName("next_min_ask") val nextMinAsk: Double = 0.0,
    @SerialName("max_ask") val maxAsk: Double = 0.0,
    val cycle: Int = 1,
    val entries: Int = 0,
    val position: AutoTradePosition? = null,
    @SerialName("last_error") val lastError: String? = null,
    val quotes: Map<String, AutoTradeQuote> = emptyMap(),
    val guards: Map<String, AutoTradeSideMetrics> = emptyMap(),
)

@Serializable
data class AutoTradeDecision(
    val time: String = "",
    val reason: String = "",
    val side: String? = null,
    val ask: Double? = null,
)

@Serializable
data class AutoTradeTradeRow(
    val id: Long = 0,
    val time: String = "",
    @SerialName("market_id") val marketId: String = "",
    val side: String = "",
    val action: String = "",
    val price: Double? = null,
    val shares: Double = 0.0,
    val result: String? = null,
    val pnl: Double? = null,
)

@Serializable
data class AutoTradeStats(
    val trades: Int = 0,
    val closed: Int = 0,
    val wins: Int = 0,
    val losses: Int = 0,
    @SerialName("win_rate") val winRate: Double? = null,
    val pnl: Double = 0.0,
)

@Serializable
data class AutoTradeMarketRow(
    @SerialName("market_id") val marketId: String = "",
    val cycles: Int = 0,
    val pnl: Double = 0.0,
)

/** `GET /api/autotrade/trades`: newest first, plus today / all-time stats and the cycles of each market. */
@Serializable
data class AutoTradeTrades(
    val mode: String = Modes.PAPER,
    val history: List<AutoTradeTradeRow> = emptyList(),
    val today: AutoTradeStats = AutoTradeStats(),
    @SerialName("all_time") val allTime: AutoTradeStats = AutoTradeStats(),
    val markets: List<AutoTradeMarketRow> = emptyList(),
)

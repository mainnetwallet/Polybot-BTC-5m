package com.mainnetwallet.polybot.data.model

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject

// Mirrors frontend/src/api/types.ts. Every field has a default so partial or older payloads still parse.

object Modes {
    const val PAPER = "paper"
    const val LIVE = "live"
}

@Serializable
data class BookSnapshot(
    @SerialName("token_id") val tokenId: String = "",
    @SerialName("market_id") val marketId: String = "",
    val side: String = "",
    @SerialName("best_bid") val bestBid: Double? = null,
    @SerialName("best_ask") val bestAsk: Double? = null,
    @SerialName("bid_size") val bidSize: Double? = null,
    @SerialName("ask_size") val askSize: Double? = null,
    @SerialName("updated_at_ms") val updatedAtMs: Double = 0.0,
    @SerialName("age_ms") val ageMs: Double? = null,
    val source: String = "",
)

@Serializable
data class Books(
    val up: BookSnapshot? = null,
    val down: BookSnapshot? = null,
)

@Serializable
data class MarketSnapshot(
    @SerialName("market_id") val marketId: String = "",
    val slug: String = "",
    @SerialName("event_slug") val eventSlug: String = "",
    @SerialName("window_start") val windowStart: String = "",
    @SerialName("window_end") val windowEnd: String = "",
    @SerialName("remaining_seconds") val remainingSeconds: Double = 0.0,
    @SerialName("duration_seconds") val durationSeconds: Double = 300.0,
    @SerialName("up_token_id") val upTokenId: String = "",
    @SerialName("down_token_id") val downTokenId: String = "",
    val status: String = "",
)

@Serializable
data class StrategyState(
    val name: String = "",
    @SerialName("in_window") val inWindow: Boolean = false,
    @SerialName("remaining_seconds") val remainingSeconds: Double? = null,
    @SerialName("up_ask") val upAsk: Double? = null,
    @SerialName("down_ask") val downAsk: Double? = null,
    @SerialName("up_armed") val upArmed: Boolean = false,
    @SerialName("down_armed") val downArmed: Boolean = false,
    val reason: String = "",
    @SerialName("stage1_threshold") val stage1Threshold: Double = 0.0,
    @SerialName("stage1_block_ask") val stage1BlockAsk: Double = 0.99,
    @SerialName("stage2_block_ask") val stage2BlockAsk: Double = 0.99,
    @SerialName("stage3_block_ask") val stage3BlockAsk: Double = 0.99,
    @SerialName("stage1_seconds") val stage1Seconds: Double = 0.0,
    @SerialName("stage1_enabled") val stage1Enabled: Boolean = false,
    @SerialName("stage2_enabled") val stage2Enabled: Boolean = false,
    @SerialName("stage3_enabled") val stage3Enabled: Boolean = false,
    @SerialName("stage2_seconds") val stage2Seconds: Double = 0.0,
    @SerialName("stage2_threshold") val stage2Threshold: Double = 0.0,
    @SerialName("stage3_seconds") val stage3Seconds: Double = 0.0,
    @SerialName("stage3_threshold") val stage3Threshold: Double = 0.0,
    @SerialName("stage0_enabled") val stage0Enabled: Boolean = false,
    @SerialName("stage0_start_seconds") val stage0StartSeconds: Double = 0.0,
    @SerialName("stage0_end_seconds") val stage0EndSeconds: Double = 0.0,
    @SerialName("stage0_min_ask") val stage0MinAsk: Double = 0.0,
    @SerialName("stage0_max_ask") val stage0MaxAsk: Double = 0.0,
    @SerialName("stage0_early_max_ask") val stage0EarlyMaxAsk: Double = 0.0,
    @SerialName("stage0_block_ask") val stage0BlockAsk: Double = 0.98,
    @SerialName("stage0_min_price_gap_usd") val stage0MinPriceGapUsd: Double = 0.0,
    @SerialName("stage0_high_min_price_gap_usd") val stage0HighMinPriceGapUsd: Double = 0.0,
    @SerialName("stage0_mid_from_ask") val stage0MidFromAsk: Double = 0.0,
    @SerialName("stage0_high_from_ask") val stage0HighFromAsk: Double = 0.0,
    @SerialName("stage0_take_profit_pct_low") val stage0TakeProfitPctLow: Double = 0.0,
    @SerialName("stage0_take_profit_pct_mid") val stage0TakeProfitPctMid: Double = 0.0,
    @SerialName("stage0_take_profit_pct_high") val stage0TakeProfitPctHigh: Double = 0.0,
    @SerialName("stage0_sell_cap_price") val stage0SellCapPrice: Double = 0.98,
    @SerialName("stage1_sell_enabled") val stage1SellEnabled: Boolean = false,
    @SerialName("stage1_sell_max_buy") val stage1SellMaxBuy: Double = 0.0,
    @SerialName("stage1_take_profit_pct") val stage1TakeProfitPct: Double = 0.0,
    @SerialName("stage1_sell_price_high") val stage1SellPriceHigh: Double = 0.0,
    @SerialName("stage2_sell_enabled") val stage2SellEnabled: Boolean = false,
    @SerialName("stage2_sell_price") val stage2SellPrice: Double = 0.0,
    @SerialName("stage0_stop_loss_pct") val stage0StopLossPct: Double = 0.0,
    @SerialName("stage1_stop_loss_pct") val stage1StopLossPct: Double = 0.0,
    @SerialName("stage2_stop_loss_pct") val stage2StopLossPct: Double = 0.0,
    @SerialName("stage3_stop_loss_pct") val stage3StopLossPct: Double = 0.0,
    @SerialName("stage0_high_buy_price") val stage0HighBuyPrice: Double = 0.0,
    @SerialName("stage0_high_buy_stop_loss_pct") val stage0HighBuyStopLossPct: Double = 0.0,
    @SerialName("stage0_high_buy_after_pct") val stage0HighBuyAfterPct: Double = 0.0,
    @SerialName("conflict_policy") val conflictPolicy: String = "",
    @SerialName("duplicate_policy") val duplicatePolicy: String = "",
)

/** The partial strategy object that every `tick` carries (StrategyEvaluation.summary() on the backend). */
@Serializable
data class StrategyTick(
    @SerialName("in_window") val inWindow: Boolean = false,
    @SerialName("remaining_seconds") val remainingSeconds: Double? = null,
    @SerialName("up_ask") val upAsk: Double? = null,
    @SerialName("down_ask") val downAsk: Double? = null,
    @SerialName("up_armed") val upArmed: Boolean = false,
    @SerialName("down_armed") val downArmed: Boolean = false,
    val reason: String = "",
)

@Serializable
data class AccountState(
    val mode: String = Modes.PAPER,
    val balance: Double = 0.0,
    @SerialName("starting_balance") val startingBalance: Double = 0.0,
    @SerialName("realized_pnl") val realizedPnl: Double = 0.0,
    @SerialName("unrealized_pnl") val unrealizedPnl: Double = 0.0,
    @SerialName("daily_pnl") val dailyPnl: Double = 0.0,
    @SerialName("trades_today") val tradesToday: Int = 0,
    @SerialName("positions_awaiting_settlement") val positionsAwaitingSettlement: Int = 0,
    @SerialName("pending_redeems") val pendingRedeems: Int = 0,
)

@Serializable
data class PositionRow(
    val id: Long = 0,
    @SerialName("market_id") val marketId: String = "",
    val side: String = "",
    val size: Double = 0.0,
    @SerialName("avg_price") val avgPrice: Double = 0.0,
    @SerialName("cost_basis") val costBasis: Double = 0.0,
    val fees: Double = 0.0,
    @SerialName("unrealized_pnl") val unrealizedPnl: Double = 0.0,
    @SerialName("realized_pnl") val realizedPnl: Double = 0.0,
    /** "" = strategy stages 0-3, "tap" = one-tap buy (its own row, held to settlement or sold by hand). */
    val tag: String = "",
    val status: String = "",
    val resolution: String? = null,
    @SerialName("awaiting_settlement") val awaitingSettlement: Boolean = false,
    @SerialName("opened_at") val openedAt: String? = null,
    @SerialName("closed_at") val closedAt: String? = null,
)

/** Server stage number of one-tap buys: a manual trade, not one of the entry stages 0-3. */
const val TAP_STAGE = 9

/** A side priced under this (40 cents) cannot be bought with a tap; the server refuses it too. */
const val TAP_MIN_ASK_DEFAULT = 0.40

/** Limits of the one-tap buy (`tap` of the state snapshot). */
@Serializable
data class TapLimits(
    @SerialName("min_usdc") val minUsdc: Double = 1.0,
    @SerialName("max_usdc") val maxUsdc: Double = 100.0,
    @SerialName("cooldown_ms") val cooldownMs: Int = 1000,
    @SerialName("min_ask") val minAsk: Double = TAP_MIN_ASK_DEFAULT,
)

/** Reply part of a one-tap buy (`tap_buy` of the state snapshot, only present on that reply). */
@Serializable
data class TapBuyResult(
    val status: String = "",
    val side: String = "",
    @SerialName("filled_size") val filledSize: Double = 0.0,
    @SerialName("avg_price") val avgPrice: Double? = null,
)

@Serializable
data class SellableHolding(
    @SerialName("market_id") val marketId: String = "",
    val side: String = "",
    val stage: Int = 0,
    val size: Double = 0.0,
    /** Average price this stage paid per share (null when the server does not know it). */
    @SerialName("entry_price") val entryPrice: Double? = null,
)

/** A limit sell kept by the bot (in code, never an exchange order): sells at the market once the bid reaches [price]. */
@Serializable
data class LimitRow(
    @SerialName("market_id") val marketId: String = "",
    val side: String = "",
    /** 0-3 = a strategy stage, 9 = the one-tap shares */
    val stage: Int = 0,
    /** share price, 0.01 to 0.99 */
    val price: Double = 0.0,
    @SerialName("set_at") val setAt: String? = null,
)

/**
 * A limit buy kept by the bot (in code, never an exchange order): once the best ask is at or below [price] the bot makes
 * ONE one-tap buy of [amount] USDC that never pays more than [price], then the limit is gone.
 */
@Serializable
data class BuyLimitRow(
    @SerialName("market_id") val marketId: String = "",
    val side: String = "",
    /** share price, 0.01 to 0.99: the buy never pays more than this */
    val price: Double = 0.0,
    /** USDC to spend */
    val amount: Double = 0.0,
    @SerialName("set_at") val setAt: String? = null,
)

@Serializable
data class OrderRow(
    val id: Long = 0,
    @SerialName("market_id") val marketId: String = "",
    val side: String = "",
    val stage: Int? = null,
    /** true for one-tap buys and their sells (stage 9 on the server) */
    val tap: Boolean = false,
    val action: String? = null,
    val status: String = "",
    @SerialName("requested_notional") val requestedNotional: Double = 0.0,
    @SerialName("requested_price") val requestedPrice: Double = 0.0,
    @SerialName("submitted_price") val submittedPrice: Double? = null,
    @SerialName("filled_size") val filledSize: Double = 0.0,
    @SerialName("avg_fill_price") val avgFillPrice: Double? = null,
    val fee: Double = 0.0,
    @SerialName("latency_ms") val latencyMs: Double? = null,
    /** How the order was sent: "proxy" (order relay), "direct", or null (paper / older orders). */
    val route: String? = null,
    @SerialName("exchange_order_id") val exchangeOrderId: String? = null,
    val error: String? = null,
    val reason: String? = null,
    val result: String? = null,
    @SerialName("result_pnl") val resultPnl: Double? = null,
    @SerialName("created_at") val createdAt: String = "",
)

@Serializable
data class LastOrder(
    @SerialName("order_id") val orderId: Long? = null,
    val side: String = "",
    val status: String = "",
    val reason: String = "",
    @SerialName("filled_size") val filledSize: Double = 0.0,
    @SerialName("avg_price") val avgPrice: Double? = null,
    @SerialName("exchange_order_id") val exchangeOrderId: String? = null,
    val error: String? = null,
    val ts: String? = null,
)

@Serializable
data class LiveReadiness(
    @SerialName("live_enabled") val liveEnabled: Boolean = false,
    @SerialName("geo_verified") val geoVerified: Boolean = false,
    @SerialName("credentials_present") val credentialsPresent: Boolean = false,
    @SerialName("funder_configured") val funderConfigured: Boolean = false,
    val ready: Boolean = false,
    val reasons: List<String> = emptyList(),
    val balance: Double? = null,
)

@Serializable
data class BtcState(
    val price: Double? = null,
    @SerialName("price_to_beat") val priceToBeat: Double? = null,
    @SerialName("price_to_beat_source") val priceToBeatSource: String? = null,
    @SerialName("price_source") val priceSource: String? = null,
    val diff: Double? = null,
    @SerialName("age_ms") val ageMs: Double? = null,
    val stale: Boolean = true,
    val connected: Boolean = false,
    val enabled: Boolean = false,
    @SerialName("last_error") val lastError: String? = null,
)

/**
 * One-tap direction hint (backend app/strategy/hint.py): which way the round leans, from the gap to the price
 * to beat, the time left and recent volatility. A hint, not a prediction; it never blocks or triggers a buy.
 */
@Serializable
data class DirectionHint(
    val available: Boolean = false,
    /** why there is no hint yet (when [available] is false) */
    val reason: String? = null,
    /** "UP" or "DOWN" */
    val lean: String? = null,
    /** "strong", "lean" or "toss-up" */
    val strength: String? = null,
    @SerialName("p_up") val pUp: Double? = null,
    @SerialName("p_down") val pDown: Double? = null,
    @SerialName("p_lean") val pLean: Double? = null,
    val gap: Double? = null,
    val sigma: Double? = null,
    @SerialName("seconds_left") val secondsLeft: Double? = null,
    /** P(side wins) minus that side's ask minus the taker fee; slippage is not included */
    @SerialName("edge_up") val edgeUp: Double? = null,
    @SerialName("edge_down") val edgeDown: Double? = null,
    /** "UP" / "DOWN": the side with the highest edge, not always the side the round leans to */
    @SerialName("best_side") val bestSide: String? = null,
    @SerialName("best_edge") val bestEdge: Double? = null,
)

@Serializable
data class MarketDataState(
    val connected: Boolean = false,
    val reconnects: Int = 0,
    @SerialName("last_message_ms") val lastMessageMs: Double? = null,
    @SerialName("last_error") val lastError: String? = null,
)

@Serializable
data class BotState(
    val status: String = "STOPPED",
    val mode: String = Modes.PAPER,
    @SerialName("kill_switch") val killSwitch: Boolean = false,
    @SerialName("started_at") val startedAt: String? = null,
    @SerialName("risk_halt") val riskHalt: String? = null,
    @SerialName("manual_ready") val manualReady: Boolean? = null,
) {
    val running: Boolean get() = status == "RUNNING"

    /** One-tap, limits and sell-now do not need the bot started (older servers: fall back to running). */
    val manualOk: Boolean get() = manualReady ?: running
    val isLive: Boolean get() = mode == Modes.LIVE
}

@Serializable
data class SoldRow(
    val status: String = "",
    val side: String = "",
    @SerialName("filled_size") val filledSize: Double = 0.0,
)

@Serializable
data class FailedRow(
    val status: String = "",
    val side: String = "",
    val message: String = "",
)

@Serializable
data class ManualSellAll(
    val sold: List<SoldRow> = emptyList(),
    val failed: List<FailedRow> = emptyList(),
)

/**
 * Buy switch and volatility guards. Off = no NEW buys in any stage; take-profit, stop-loss and settlement keep
 * running. [offBy] is "gap_guard", "trend_guard" or "manual" while buying is off.
 */
@Serializable
data class BuyGuardState(
    @SerialName("buys_enabled") val buysEnabled: Boolean = true,
    @SerialName("off_by") val offBy: String? = null,
    val reason: String? = null,
    val since: String? = null,
    /** When buying switches itself back on (UTC ISO); null while buying is on or auto-resume is off. */
    @SerialName("resume_at") val resumeAt: String? = null,
    /** Auto-resume wait after a guard trip, in minutes (0 = never switch back on by itself). */
    @SerialName("resume_minutes") val resumeMinutes: Int = 60,
    @SerialName("gap_limit_usd") val gapLimitUsd: Double = 0.0,
    @SerialName("gap_now_usd") val gapNowUsd: Double? = null,
    @SerialName("trend_limit_usd") val trendLimitUsd: Double = 0.0,
    @SerialName("trend_markets") val trendMarkets: Int = 3,
    @SerialName("trend_now_usd") val trendNowUsd: Double? = null,
    val disarmed: List<String> = emptyList(),
    @SerialName("telegram_enabled") val telegramEnabled: Boolean = false,
) {
    /** Short label for the reason buying is off ("BTC gap", "BTC trend", "turned off"). */
    val offLabel: String
        get() = when (offBy) {
            "gap_guard" -> "BTC gap too large"
            "trend_guard" -> "BTC trend too large"
            else -> "Buying turned off"
        }

    /** True when the operator turned buying off (no hourly timer: it stays off until the next day starts). */
    val isManualOff: Boolean
        get() = offBy == "manual"

    /** Minutes (rounded up) until buying switches itself back on, or null when it will not. */
    fun minutesUntilResume(nowMs: Long): Long? {
        val at = resumeAt ?: return null
        val atMs = runCatching { java.time.Instant.parse(at).toEpochMilli() }.getOrNull() ?: return null
        return maxOf(0L, (atMs - nowMs + 59_999L) / 60_000L)
    }
}

@Serializable
data class Snapshot(
    @SerialName("server_time") val serverTime: String = "",
    val bot: BotState = BotState(),
    val market: MarketSnapshot? = null,
    val books: Books = Books(),
    val strategy: StrategyState = StrategyState(),
    val account: AccountState = AccountState(),
    val positions: List<PositionRow> = emptyList(),
    @SerialName("open_orders") val openOrders: List<OrderRow> = emptyList(),
    val sellable: List<SellableHolding> = emptyList(),
    /** the operator's limit sells of the live market (bot-managed, not exchange orders) */
    val limits: List<LimitRow> = emptyList(),
    /** the operator's limit buys of the live market (bot-managed, one one-tap buy each when the ask falls to the limit) */
    @SerialName("buy_limits") val buyLimits: List<BuyLimitRow> = emptyList(),
    val tap: TapLimits? = null,
    @SerialName("tap_buy") val tapBuy: TapBuyResult? = null,
    @SerialName("manual_sell_all") val manualSellAll: ManualSellAll? = null,
    @SerialName("last_order") val lastOrder: LastOrder? = null,
    @SerialName("market_data") val marketData: MarketDataState = MarketDataState(),
    val btc: BtcState? = null,
    /** null on an older backend that has no direction hint */
    val hint: DirectionHint? = null,
    @SerialName("buy_guard") val buyGuard: BuyGuardState? = null,
    /** the compact Auto Trade state; null on an older backend that has no Auto Trade */
    val autotrade: AutoTradeState? = null,
    val live: LiveReadiness = LiveReadiness(),
    val config: Map<String, JsonElement> = emptyMap(),
)

/** `tick` event: pushed on every order-book event, merged into the last snapshot. */
@Serializable
data class Tick(
    @SerialName("server_time_ms") val serverTimeMs: Double = 0.0,
    @SerialName("remaining_seconds") val remainingSeconds: Double? = null,
    val books: Books = Books(),
    val strategy: StrategyTick? = null,
    val hint: DirectionHint? = null,
)

@Serializable
data class Analytics(
    val mode: String = Modes.PAPER,
    @SerialName("total_trades") val totalTrades: Int = 0,
    @SerialName("closed_trades") val closedTrades: Int = 0,
    val wins: Int = 0,
    val losses: Int = 0,
    @SerialName("win_rate") val winRate: Double? = null,
    @SerialName("total_pnl") val totalPnl: Double = 0.0,
    @SerialName("realized_pnl") val realizedPnl: Double = 0.0,
    @SerialName("unrealized_pnl") val unrealizedPnl: Double = 0.0,
    @SerialName("avg_entry_price") val avgEntryPrice: Double? = null,
    @SerialName("fees_paid") val feesPaid: Double = 0.0,
    @SerialName("volume_usdc") val volumeUsdc: Double = 0.0,
)

@Serializable
data class TriggerRow(
    val id: Long = 0,
    @SerialName("market_id") val marketId: String = "",
    val side: String = "",
    @SerialName("best_ask") val bestAsk: Double = 0.0,
    @SerialName("ask_size") val askSize: Double? = null,
    @SerialName("remaining_seconds") val remainingSeconds: Double = 0.0,
    val threshold: Double = 0.0,
    val triggered: Boolean = false,
    val decision: String = "",
    val reason: String = "",
    @SerialName("created_at") val createdAt: String = "",
)

@Serializable
data class LogRow(
    val id: Long? = null,
    val level: String = "INFO",
    val category: String = "",
    val message: String = "",
    val payload: JsonObject? = null,
    val mode: String? = null,
    @SerialName("created_at") val createdAt: String = "",
)

@Serializable
data class HealthInfo(
    val status: String = "",
    @SerialName("bot_status") val botStatus: String = "",
    val mode: String = "",
)

/** One step of the order-book history used by the sparklines (best ask per side, BTC price). */
data class PriceHistory(
    val up: List<Float> = emptyList(),
    val down: List<Float> = emptyList(),
    val btc: List<Float> = emptyList(),
)

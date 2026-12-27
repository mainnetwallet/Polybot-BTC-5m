package com.mainnetwallet.polybot.data.net

import com.mainnetwallet.polybot.core.AppJson
import com.mainnetwallet.polybot.data.model.Analytics
import com.mainnetwallet.polybot.data.model.AutoTradeDecision
import com.mainnetwallet.polybot.data.model.AutoTradeState
import com.mainnetwallet.polybot.data.model.AutoTradeTrades
import com.mainnetwallet.polybot.data.model.HealthInfo
import com.mainnetwallet.polybot.data.model.LiveReadiness
import com.mainnetwallet.polybot.data.model.LogRow
import com.mainnetwallet.polybot.data.model.OrderRow
import com.mainnetwallet.polybot.data.model.PositionRow
import com.mainnetwallet.polybot.data.model.Snapshot
import com.mainnetwallet.polybot.data.model.TriggerRow
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.serialization.KSerializer
import kotlinx.serialization.builtins.ListSerializer
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put

/** Typed view of the backend REST API (backend/app/api/routes.py). Errors are [ApiException]s. */
class BotApi(private val client: ApiClient) {
    /** The server's picture of Polymarket's price row (base64), why there is none, and how live it is. */
    suspend fun priceView(): Triple<String, String, String> = withContext(Dispatchers.Default) {
        val body = AppJson.parseToJsonElement(client.send("GET", "/api/price-view")).jsonObject
        val text = { key: String -> body[key]?.jsonPrimitive?.content.orEmpty() }
        Triple(text("image"), text("error"), text("info"))
    }


    private suspend fun <T> call(
        method: String,
        path: String,
        serializer: KSerializer<T>,
        body: JsonObject? = null,
    ): T {
        val text = client.send(method, path, body?.toString())
        return try {
            // a full state or 200 log rows are big: decode them away from the main thread
            withContext(Dispatchers.Default) { AppJson.decodeFromString(serializer, text) }
        } catch (e: IllegalArgumentException) {
            throw ApiException(ApiException.Kind.BadResponse, "The PC sent a reply the app could not read.")
        }
    }

    // ---- open endpoints --------------------------------------------------------------------------------------

    /** `GET /healthz`: no token needed. Used to tell "tunnel reachable" from "token valid". */
    suspend fun healthz(): String = client.send("GET", "/healthz", authenticated = false)

    suspend fun health(): HealthInfo =
        AppJson.decodeFromString(HealthInfo.serializer(), client.send("GET", "/api/health", authenticated = false))

    // ---- state & control -------------------------------------------------------------------------------------

    suspend fun state(): Snapshot = call("GET", "/api/state", Snapshot.serializer())

    suspend fun startBot(confirmLive: Boolean, phrase: String): Snapshot =
        call(
            "POST", "/api/bot/start", Snapshot.serializer(),
            buildJsonObject { put("confirm_live", confirmLive); put("confirmation_phrase", phrase) },
        )

    suspend fun stopBot(): Snapshot = call("POST", "/api/bot/stop", Snapshot.serializer(), JsonObject(emptyMap()))

    suspend fun switchMode(mode: String, confirmLive: Boolean, phrase: String): Snapshot =
        call(
            "POST", "/api/mode", Snapshot.serializer(),
            buildJsonObject { put("mode", mode); put("confirm_live", confirmLive); put("confirmation_phrase", phrase) },
        )

    suspend fun killSwitch(active: Boolean): Snapshot =
        call("POST", "/api/kill-switch", Snapshot.serializer(), buildJsonObject { put("active", active) })

    /** Turn NEW buys on/off for every stage. Exits and settlement are not affected. */
    suspend fun setBuys(enabled: Boolean): Snapshot =
        call("POST", "/api/buys", Snapshot.serializer(), buildJsonObject { put("enabled", enabled) })

    suspend fun sellNow(marketId: String, side: String, stage: Int): Snapshot =
        call(
            "POST", "/api/orders/sell", Snapshot.serializer(),
            buildJsonObject { put("market_id", marketId); put("side", side); put("stage", stage) },
        )

    /**
     * Limit sell: the bot (not the exchange) watches [price] (0.01 to 0.99) and sells at the market once the best
     * bid reaches it, never below it. There is no exchange order, so nothing has to be cancelled before a manual Sell.
     */
    suspend fun setLimit(marketId: String, side: String, stage: Int, price: Double): Snapshot =
        call(
            "POST", "/api/orders/limit", Snapshot.serializer(),
            buildJsonObject { put("market_id", marketId); put("side", side); put("stage", stage); put("price", price) },
        )

    /** Remove a limit sell (nothing to cancel on the exchange). */
    suspend fun cancelLimit(marketId: String, side: String, stage: Int): Snapshot =
        call(
            "POST", "/api/orders/limit/cancel", Snapshot.serializer(),
            buildJsonObject { put("market_id", marketId); put("side", side); put("stage", stage) },
        )

    /**
     * Limit buy: the bot (not the exchange) watches [price] (0.01 to 0.99) and, once the best ask is at or below it,
     * makes ONE one-tap buy of [amount] USDC that never pays more than [price]. Nothing rests on the exchange.
     */
    suspend fun setBuyLimit(marketId: String, side: String, price: Double, amount: Double): Snapshot =
        call(
            "POST", "/api/orders/limit-buy", Snapshot.serializer(),
            buildJsonObject { put("market_id", marketId); put("side", side); put("price", price); put("amount", amount) },
        )

    /** Remove a limit buy (nothing to cancel on the exchange). */
    suspend fun cancelBuyLimit(marketId: String, side: String): Snapshot =
        call(
            "POST", "/api/orders/limit-buy/cancel", Snapshot.serializer(),
            buildJsonObject { put("market_id", marketId); put("side", side) },
        )

    /** One-tap buy of [amount] USDC. [requestId] makes a request the network repeats buy only once. */
    suspend fun tapBuy(marketId: String, side: String, amount: Double, requestId: String, minAsk: Double? = null): Snapshot =
        call(
            "POST", "/api/orders/tap-buy", Snapshot.serializer(),
            buildJsonObject {
                put("market_id", marketId)
                put("side", side)
                put("amount", amount)
                put("request_id", requestId)
                // the owner's lowest share price (One-tap settings); the server refuses a cheaper side
                if (minAsk != null) put("min_ask", minAsk)
            },
        )

    /** [scope] "stages" = Sell all (strategy stages 0-3, never the one-tap shares), "tap" = Sell all tap. */
    suspend fun sellAll(marketId: String, scope: String = "stages"): Snapshot =
        call(
            "POST", "/api/orders/sell-all", Snapshot.serializer(),
            buildJsonObject { put("market_id", marketId); put("scope", scope) },
        )

    // ---- settings --------------------------------------------------------------------------------------------

    suspend fun settings(): Map<String, JsonElement> =
        parseObject(client.send("GET", "/api/settings"))

    suspend fun patchSettings(changes: Map<String, JsonElement>): Map<String, JsonElement> =
        parseObject(client.send("PATCH", "/api/settings", JsonObject(changes).toString()))

    suspend fun resetSettings(): Map<String, JsonElement> =
        parseObject(client.send("POST", "/api/settings/reset", "{}"))

    // ---- Auto Trade (separate system, own Start/Stop; backend/app/autotrade/api.py) -------------------------

    suspend fun autoTradeState(): AutoTradeState = call("GET", "/api/autotrade/state", AutoTradeState.serializer())

    suspend fun autoTradeSettings(): Map<String, JsonElement> =
        parseObject(client.send("GET", "/api/autotrade/settings"))

    suspend fun autoTradePatchSettings(changes: Map<String, JsonElement>): Map<String, JsonElement> =
        parseObject(client.send("PATCH", "/api/autotrade/settings", JsonObject(changes).toString()))

    suspend fun autoTradeResetSettings(): Map<String, JsonElement> =
        parseObject(client.send("POST", "/api/autotrade/settings/reset", "{}"))

    suspend fun autoTradeStart(confirmLive: Boolean, phrase: String): AutoTradeState =
        call(
            "POST", "/api/autotrade/start", AutoTradeState.serializer(),
            buildJsonObject { put("confirm_live", confirmLive); put("confirmation_phrase", phrase) },
        )

    /** No new buys. An open Auto Trade position keeps being managed (sold at the target or settled). */
    suspend fun autoTradeStop(): AutoTradeState =
        call("POST", "/api/autotrade/stop", AutoTradeState.serializer(), JsonObject(emptyMap()))

    /** Sells the open Auto Trade position at the market (never touches the strategy or one-tap shares). */
    suspend fun autoTradeSellAll(): AutoTradeState =
        call("POST", "/api/autotrade/sell-all", AutoTradeState.serializer(), JsonObject(emptyMap()))

    /** Starts today's loss / profit count again from zero, so a reached daily limit stops blocking Auto Trade. */
    suspend fun autoTradeResetDaily(): AutoTradeState =
        call(
            "POST", "/api/autotrade/daily/reset", AutoTradeState.serializer(),
            buildJsonObject { put("confirm", true) },
        )

    suspend fun autoTradeTrades(mode: String, limit: Int = 100): AutoTradeTrades =
        call("GET", "/api/autotrade/trades?mode=$mode&limit=$limit", AutoTradeTrades.serializer())

    /** Newest first. */
    suspend fun autoTradeDecisions(): List<AutoTradeDecision> =
        call("GET", "/api/autotrade/decisions", ListSerializer(AutoTradeDecision.serializer()))

    // ---- history & analytics ---------------------------------------------------------------------------------

    suspend fun orders(mode: String, limit: Int = 100): List<OrderRow> =
        call("GET", "/api/orders?mode=$mode&limit=$limit", ListSerializer(OrderRow.serializer()))

    suspend fun positions(mode: String, limit: Int = 100): List<PositionRow> =
        call("GET", "/api/positions?mode=$mode&limit=$limit", ListSerializer(PositionRow.serializer()))

    suspend fun analytics(mode: String): Analytics =
        call("GET", "/api/analytics?mode=$mode", Analytics.serializer())

    suspend fun triggers(limit: Int = 100): List<TriggerRow> =
        call("GET", "/api/triggers?limit=$limit", ListSerializer(TriggerRow.serializer()))

    suspend fun logs(limit: Int = 200): List<LogRow> =
        call("GET", "/api/logs?limit=$limit", ListSerializer(LogRow.serializer()))

    // ---- live readiness & maintenance ------------------------------------------------------------------------

    suspend fun liveReadiness(): LiveReadiness = call("GET", "/api/live/readiness", LiveReadiness.serializer())

    /** `POST /api/live/validate`: returns the raw reply (balance, allowance) as text for display. */
    suspend fun validateLive(): String = client.send("POST", "/api/live/validate", "{}")

    suspend fun resetPaper(balance: Double): Snapshot =
        call(
            "POST", "/api/paper/reset", Snapshot.serializer(),
            buildJsonObject { put("balance", balance); put("confirm", true) },
        )

    suspend fun clearOrders(): Snapshot =
        call("POST", "/api/orders/clear", Snapshot.serializer(), buildJsonObject { put("confirm", true) })

    suspend fun resetDaily(): Snapshot =
        call("POST", "/api/daily/reset", Snapshot.serializer(), buildJsonObject { put("confirm", true) })

    suspend fun resetServer(phrase: String): Snapshot =
        call(
            "POST", "/api/server/reset", Snapshot.serializer(),
            buildJsonObject { put("confirm", true); put("confirmation_phrase", phrase) },
        )

    private fun parseObject(text: String): Map<String, JsonElement> = try {
        AppJson.parseToJsonElement(text).jsonObject.toMap()
    } catch (e: IllegalArgumentException) {
        throw ApiException(ApiException.Kind.BadResponse, "The PC sent a reply the app could not read.")
    }
}

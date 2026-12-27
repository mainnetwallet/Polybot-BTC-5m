package com.mainnetwallet.polybot.data.net

import com.mainnetwallet.polybot.core.AppJson
import kotlinx.coroutines.channels.BufferOverflow
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.withTimeoutOrNull
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import okio.ByteString

/** The server's pictures of Polymarket's price row, pushed over `/api/price-view/ws`. */
class PriceStream(
    private val client: OkHttpClient,
    private val endpoint: Endpoint,
    private val token: () -> String,
) {
    sealed interface Event {
        class Picture(val jpeg: ByteArray) : Event
        data class Status(val live: Boolean, val error: String, val info: String) : Event
    }

    /** One connection: returns when it closes or says nothing for [SILENCE_MS]. */
    suspend fun watch(onEvent: suspend (Event) -> Unit) {
        // A slow phone skips old pictures instead of falling behind.
        val events = Channel<Event>(4, BufferOverflow.DROP_OLDEST)
        val url = UrlUtils.wsUrl(endpoint.currentBase(), token().trim(), "/api/price-view/ws")
        val socket = client.newWebSocket(
            Request.Builder().url(url).build(),
            object : WebSocketListener() {
                override fun onMessage(webSocket: WebSocket, text: String) {
                    val body = runCatching { AppJson.parseToJsonElement(text).jsonObject }.getOrNull() ?: return
                    val value = { key: String -> body[key]?.jsonPrimitive?.content.orEmpty() }
                    events.trySend(Event.Status(value("live") == "true", value("error"), value("info")))
                }

                override fun onMessage(webSocket: WebSocket, bytes: ByteString) {
                    events.trySend(Event.Picture(bytes.toByteArray()))
                }

                override fun onClosing(webSocket: WebSocket, code: Int, reason: String) {
                    webSocket.close(1000, null)
                    events.close()
                }

                override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
                    events.close()
                }
            },
        )
        try {
            while (true) {
                val event = withTimeoutOrNull(SILENCE_MS) { events.receiveCatching().getOrNull() } ?: return
                onEvent(event)
            }
        } finally {
            socket.cancel()
        }
    }

    private companion object {
        const val SILENCE_MS = 8_000L
    }
}

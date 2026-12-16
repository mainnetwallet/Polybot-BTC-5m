package com.mainnetwallet.polybot.ui.autotrade

import androidx.lifecycle.ViewModel
import com.mainnetwallet.polybot.data.ActionResult
import com.mainnetwallet.polybot.data.model.AutoTradeDecision
import com.mainnetwallet.polybot.data.model.AutoTradeState
import com.mainnetwallet.polybot.data.model.AutoTradeTrades
import com.mainnetwallet.polybot.data.model.Modes
import com.mainnetwallet.polybot.data.net.ApiException
import com.mainnetwallet.polybot.data.net.BotApi
import com.mainnetwallet.polybot.domain.AutoTradeSpec
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.isActive
import kotlinx.serialization.json.JsonElement

/** How often the page re-reads the state, and how many state reads pass between decision / trade reads. */
const val AUTOTRADE_POLL_MS = 1000L
const val AUTOTRADE_DECISIONS_EVERY = 2
const val AUTOTRADE_TRADES_EVERY = 10

/**
 * Auto Trade page: the state (own Start/Stop, position, guards), the decision feed, the trade history and the
 * settings. Nothing runs by itself: the screen drives [poll] while it is visible and calls the actions, so the
 * ViewModel can be tested without Android. It never touches the main bot's snapshot or Start/Stop.
 */
class AutoTradeViewModel(private val api: BotApi) : ViewModel() {
    data class State(
        val loading: Boolean = true,
        val state: AutoTradeState? = null,
        val decisions: List<AutoTradeDecision> = emptyList(),
        val trades: AutoTradeTrades? = null,
        /** the saved settings (server values); null until the first read */
        val settings: Map<String, JsonElement>? = null,
        val error: String? = null,
    )

    private val _state = MutableStateFlow(State())
    val state: StateFlow<State> = _state

    private fun failed(e: ApiException) = _state.update { it.copy(loading = false, error = e.message) }

    suspend fun refreshState() {
        try {
            val next = api.autoTradeState()
            _state.update { it.copy(loading = false, state = next, error = null) }
        } catch (e: ApiException) {
            failed(e)
        }
    }

    suspend fun refreshDecisions() {
        try {
            val rows = api.autoTradeDecisions().take(MAX_DECISIONS)
            _state.update { it.copy(decisions = rows) }
        } catch (_: ApiException) {
            // keep what is on screen; the state read reports a broken connection
        }
    }

    suspend fun refreshTrades() {
        try {
            val mode = _state.value.state?.mode ?: Modes.PAPER
            val trades = api.autoTradeTrades(mode, MAX_TRADES)
            _state.update { it.copy(trades = trades) }
        } catch (_: ApiException) {
            // keep what is on screen
        }
    }

    suspend fun loadSettings() {
        try {
            val settings = api.autoTradeSettings()
            _state.update { it.copy(settings = settings) }
        } catch (e: ApiException) {
            failed(e)
        }
    }

    /** Everything once (first show, pull to refresh). */
    suspend fun refreshAll() {
        refreshState()
        refreshDecisions()
        refreshTrades()
        if (_state.value.settings == null) loadSettings()
    }

    /** Re-reads the page while the caller's coroutine is alive: state every second, the rest less often. */
    suspend fun poll() {
        var tick = 0
        while (currentCoroutineContext().isActive) {
            refreshState()
            if (tick % AUTOTRADE_DECISIONS_EVERY == 0) refreshDecisions()
            if (tick % AUTOTRADE_TRADES_EVERY == 0) refreshTrades()
            if (tick == 0 && _state.value.settings == null) loadSettings()
            tick++
            delay(AUTOTRADE_POLL_MS)
        }
    }

    // ---- actions: each returns the message for the snackbar --------------------------------------------------

    private suspend fun act(okMessage: (AutoTradeState) -> String, block: suspend () -> AutoTradeState): ActionResult =
        try {
            val next = block()
            _state.update { it.copy(state = next, error = null) }
            ActionResult(true, okMessage(next))
        } catch (e: ApiException) {
            ActionResult(false, e.message ?: "Request failed")
        }

    /** [phrase] is the LIVE confirmation phrase; it is ignored in paper mode. */
    suspend fun start(phrase: String): ActionResult {
        val live = _state.value.state?.mode == Modes.LIVE
        val result = act(
            { if (live) "Auto Trade started (LIVE). Real orders can be submitted." else "Auto Trade started (paper)." },
        ) { api.autoTradeStart(live, phrase) }
        if (result.ok) refreshDecisions()
        return result
    }

    suspend fun stop(): ActionResult =
        act({ s ->
            if (s.position != null) "Auto Trade stopped. The open position is still managed until it is sold."
            else "Auto Trade stopped. No new buys."
        }) { api.autoTradeStop() }

    suspend fun sellAll(): ActionResult {
        val result = act({ "Sold the Auto Trade position." }) { api.autoTradeSellAll() }
        if (result.ok) refreshTrades()
        return result
    }

    suspend fun resetDaily(): ActionResult =
        act({ "Daily limit reset. Start Auto Trade again." }) { api.autoTradeResetDaily() }

    /** Validates the draft the same way the server does, sends only what changed and keeps the saved values. */
    suspend fun saveSettings(draft: Map<String, String>): ActionResult {
        val errors = AutoTradeSpec.validate(draft)
        if (errors.isNotEmpty()) return ActionResult(false, "Fix the highlighted fields first.")
        val saved = _state.value.settings ?: return ActionResult(false, "Settings are not loaded yet.")
        val changes = AutoTradeSpec.diff(draft, saved)
        if (changes.isEmpty()) return ActionResult(true, "Nothing changed.")
        return try {
            val next = api.autoTradePatchSettings(changes)
            _state.update { it.copy(settings = next, error = null) }
            ActionResult(true, "Auto Trade settings saved.")
        } catch (e: ApiException) {
            ActionResult(false, e.message ?: "Could not save the settings")
        }
    }

    suspend fun resetSettings(): ActionResult = try {
        val next = api.autoTradeResetSettings()
        _state.update { it.copy(settings = next, error = null) }
        ActionResult(true, "Auto Trade settings reset to the defaults.")
    } catch (e: ApiException) {
        ActionResult(false, e.message ?: "Could not reset the settings")
    }

    private companion object {
        const val MAX_DECISIONS = 50
        const val MAX_TRADES = 100
    }
}

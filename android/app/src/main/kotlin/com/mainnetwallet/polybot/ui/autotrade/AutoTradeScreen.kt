package com.mainnetwallet.polybot.ui.autotrade

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.saveable.rememberSaveableStateHolder
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.LifecycleStartEffect
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.mainnetwallet.polybot.data.ActionResult
import com.mainnetwallet.polybot.data.model.AutoTradePosition
import com.mainnetwallet.polybot.data.model.AutoTradeState
import com.mainnetwallet.polybot.data.model.Modes
import com.mainnetwallet.polybot.domain.AutoTradeSpec
import com.mainnetwallet.polybot.domain.autoTradeHasPosition
import com.mainnetwallet.polybot.domain.autoTradeReasonText
import com.mainnetwallet.polybot.domain.autoTradeStatusView
import com.mainnetwallet.polybot.domain.autoTradeWindowProgress
import com.mainnetwallet.polybot.ui.Fmt
import com.mainnetwallet.polybot.ui.LocalUi
import com.mainnetwallet.polybot.ui.components.EmptyState
import com.mainnetwallet.polybot.ui.components.KeyValueRow
import com.mainnetwallet.polybot.ui.components.Pill
import com.mainnetwallet.polybot.ui.components.PolyPullToRefresh
import com.mainnetwallet.polybot.ui.components.ProCard
import com.mainnetwallet.polybot.ui.components.ProSectionHeader
import com.mainnetwallet.polybot.ui.components.SegmentedTabs
import com.mainnetwallet.polybot.ui.components.SidePill
import com.mainnetwallet.polybot.ui.components.SkeletonCard
import com.mainnetwallet.polybot.ui.components.ToneChip
import com.mainnetwallet.polybot.ui.components.pnlColor
import com.mainnetwallet.polybot.ui.graphViewModel
import com.mainnetwallet.polybot.ui.safety.ConfirmDialog
import com.mainnetwallet.polybot.ui.safety.PhraseDialog
import com.mainnetwallet.polybot.ui.theme.Mono
import com.mainnetwallet.polybot.ui.theme.Poly
import com.mainnetwallet.polybot.ui.theme.Space
import kotlinx.coroutines.launch

private enum class AutoDialog { StartPaper, StartLive, Sell, ResetDaily }

/** The sub-tabs of the page, so that each part has its own screen instead of one long scroll. */
private enum class AutoTab(val label: String) {
    Live("Live"),
    Guards("Guards"),
    Log("Log"),
    History("History"),
    Setup("Setup"),
}

/**
 * Auto Trade tab, split into sub-tabs: Live (its own Start/Stop, independent from the engine controls in the top
 * bar, the live market and the open position), Guards, Log (the decision feed), History and Setup (the settings).
 * The page re-reads the PC every second while it is on screen.
 */
@Composable
fun AutoTradeScreen(modifier: Modifier = Modifier) {
    val vm: AutoTradeViewModel = graphViewModel()
    val page by vm.state.collectAsStateWithLifecycle()
    val host = LocalUi.current
    val scope = rememberCoroutineScope()
    var refreshing by remember { mutableStateOf(false) }
    var busy by remember { mutableStateOf(false) }
    var dialog by remember { mutableStateOf<AutoDialog?>(null) }
    var tab by rememberSaveable { mutableStateOf(AutoTab.Live) }
    // keeps the scroll position and the open settings group of each sub-tab
    val tabStates = rememberSaveableStateHolder()
    // Unsaved setting edits live here so that switching sub-tabs keeps them; a new server copy restarts the draft.
    var draft by remember(page.settings) { mutableStateOf(AutoTradeSpec.toDraft(page.settings ?: emptyMap())) }

    // Poll only while the tab is visible and the app is in the foreground.
    LifecycleStartEffect(vm) {
        val job = scope.launch { vm.poll() }
        onStopOrDispose { job.cancel() }
    }

    // One request at a time: the buttons stay disabled while it is in flight and the answer goes to the snackbar.
    val perform: (suspend () -> ActionResult) -> Unit = { block ->
        if (!busy) {
            busy = true
            scope.launch {
                val result = block()
                busy = false
                host.report(result)
            }
        }
    }

    val state = page.state
    PolyPullToRefresh(
        isRefreshing = refreshing,
        onRefresh = {
            refreshing = true
            scope.launch {
                vm.refreshAll()
                refreshing = false
            }
        },
        modifier = modifier.fillMaxSize(),
    ) {
        if (state == null) {
            Column(
                Modifier
                    .fillMaxSize()
                    .padding(Space.md),
                verticalArrangement = Arrangement.spacedBy(Space.sm),
            ) {
                if (page.loading) {
                    SkeletonCard(lines = 3)
                    SkeletonCard(lines = 4)
                } else {
                    EmptyState(
                        title = "Could not load Auto Trade",
                        hint = page.error ?: "Pull down to try again.",
                    )
                }
            }
        } else {
            Column(Modifier.fillMaxSize()) {
                SegmentedTabs(
                    labels = AutoTab.entries.map { it.label },
                    selected = tab.ordinal,
                    onSelect = { tab = AutoTab.entries[it] },
                    modifier = Modifier.padding(start = Space.md, top = Space.sm, end = Space.md),
                    // a bubble on Live while a position is open
                    counts = listOf(if (state.position != null) 1 else 0),
                )
                val listModifier = Modifier
                    .fillMaxWidth()
                    .weight(1f)
                tabStates.SaveableStateProvider(tab.name) {
                    LazyColumn(
                        listModifier,
                        contentPadding = PaddingValues(Space.md),
                        verticalArrangement = Arrangement.spacedBy(Space.sm),
                    ) {
                        when (tab) {
                            AutoTab.Live -> {
                                item(key = "header") {
                                    HeaderCard(
                                        state = state,
                                        error = page.error,
                                        busy = busy,
                                        onStart = {
                                            host.tap()
                                            dialog = if (state.mode == Modes.LIVE) AutoDialog.StartLive
                                            else AutoDialog.StartPaper
                                        },
                                        onStop = {
                                            host.tap()
                                            perform { vm.stop() }
                                        },
                                        onResetDaily = {
                                            host.tap()
                                            dialog = AutoDialog.ResetDaily
                                        },
                                    )
                                }
                                item(key = "live") { LivePanel(state) }
                                state.position?.let { position ->
                                    item(key = "position") {
                                        PositionCard(position = position, busy = busy, onSell = {
                                            host.tap()
                                            dialog = AutoDialog.Sell
                                        })
                                    }
                                }
                            }
                            AutoTab.Guards -> item(key = "guards") { GuardsCard(state, page.settings) }
                            AutoTab.Log -> item(key = "decisions") { DecisionsCard(page.decisions) }
                            AutoTab.History -> item(key = "history") { HistoryCard(page.trades) }
                            AutoTab.Setup -> item(key = "settings") {
                                SettingsCard(
                                    saved = page.settings,
                                    draft = draft,
                                    onDraftChange = { draft = it },
                                    busy = busy,
                                    onSave = {
                                        val edited = draft
                                        perform { vm.saveSettings(edited) }
                                    },
                                    onReset = { perform { vm.resetSettings() } },
                                )
                            }
                        }
                    }
                }
            }
        }
    }

    when (dialog) {
        AutoDialog.StartPaper -> ConfirmDialog(
            title = "Start Auto Trade?",
            text = "Auto Trade will buy and sell by itself in the last seconds of each market (paper mode, no real " +
                "money). It is separate from the engine's Start/Stop in the top bar.",
            confirmLabel = "Start",
            onConfirm = { perform { vm.start("") } },
            onDismiss = { dialog = null },
        )
        AutoDialog.StartLive -> PhraseDialog(
            title = "Start Auto Trade (LIVE)",
            body = "Auto Trade will send real orders with real money. Type the confirmation phrase (default: GO LIVE).",
            confirmLabel = "Start LIVE",
            hint = "Confirmation phrase",
            onSubmit = { phrase -> vm.start(phrase) },
            onDismiss = { dialog = null },
        )
        AutoDialog.Sell -> ConfirmDialog(
            title = "Sell the Auto Trade position?",
            text = "Sells the open Auto Trade shares at the market now. Strategy and one-tap shares are not touched.",
            confirmLabel = "Sell",
            onConfirm = { perform { vm.sellAll() } },
            onDismiss = { dialog = null },
            destructive = true,
        )
        AutoDialog.ResetDaily -> ConfirmDialog(
            title = "Reset daily limit?",
            text = "Today's Auto Trade loss and profit count go back to zero, so a reached daily limit stops " +
                "blocking buys. Orders and positions stay. Then press Start Auto Trade again.",
            confirmLabel = "Reset",
            onConfirm = { perform { vm.resetDaily() } },
            onDismiss = { dialog = null },
        )
        null -> Unit
    }
}

@Composable
private fun HeaderCard(
    state: AutoTradeState,
    error: String?,
    busy: Boolean,
    onStart: () -> Unit,
    onStop: () -> Unit,
    onResetDaily: () -> Unit,
) {
    val c = Poly.colors
    val scheme = MaterialTheme.colorScheme
    val view = autoTradeStatusView(state.status, state.reason)
    ProCard(accent = if (state.running) c.up else null) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                Text("Auto Trade", style = MaterialTheme.typography.titleLarge)
                Text(
                    "Its own Start/Stop. It does not depend on the engine controls above.",
                    style = MaterialTheme.typography.bodySmall,
                    color = scheme.onSurfaceVariant,
                )
            }
            if (state.mode == Modes.LIVE) Pill("LIVE", c.live, c.liveContainer)
            else Pill("PAPER", scheme.onSurfaceVariant, scheme.surfaceVariant)
        }
        ToneChip(view.label, view.tone)
        val problem = state.lastError ?: error
        if (problem != null) {
            Text(problem, style = MaterialTheme.typography.bodySmall, color = scheme.error)
        }
        if (state.running) {
            Button(
                onClick = onStop,
                enabled = !busy,
                colors = ButtonDefaults.buttonColors(containerColor = scheme.error, contentColor = scheme.onError),
                modifier = Modifier
                    .fillMaxWidth()
                    .height(56.dp),
            ) { Text("Stop Auto Trade", style = MaterialTheme.typography.titleMedium) }
        } else {
            Button(
                onClick = onStart,
                enabled = !busy,
                modifier = Modifier
                    .fillMaxWidth()
                    .height(56.dp),
            ) { Text("Start Auto Trade", style = MaterialTheme.typography.titleMedium) }
        }
        OutlinedButton(
            onClick = onResetDaily,
            enabled = !busy,
            modifier = Modifier.fillMaxWidth(),
        ) { Text("Reset daily limit") }
        if (autoTradeHasPosition(state.status) && !state.running) {
            Text(
                "Stopped: no new buys. The open position is still sold at the target or held to settlement.",
                style = MaterialTheme.typography.bodySmall,
                color = scheme.onSurfaceVariant,
            )
        }
    }
}

@Composable
private fun LivePanel(state: AutoTradeState) {
    val c = Poly.colors
    val scheme = MaterialTheme.colorScheme
    val progress = autoTradeWindowProgress(state.secondsLeft, state.windowSeconds)
    ProCard {
        ProSectionHeader(
            title = "Live market",
            subtitle = state.marketId?.let { Fmt.shortId(it) } ?: "No market yet",
            trailing = {
                Text(state.secondsLeft?.let { Fmt.clock(it) } ?: "—", style = Mono.large)
            },
        )
        Box(
            Modifier
                .fillMaxWidth()
                .height(6.dp)
                .clip(RoundedCornerShape(50))
                .background(scheme.surfaceVariant),
        ) {
            Box(
                Modifier
                    .fillMaxWidth(progress)
                    .fillMaxHeight()
                    .background(if (state.inWindow) c.ringStage else c.ringWaiting),
            )
        }
        Text(
            if (state.inWindow) "Inside the entry window (last ${state.windowSeconds} s)"
            else "The entry window opens at ${state.windowSeconds} s left",
            style = MaterialTheme.typography.bodySmall,
            color = scheme.onSurfaceVariant,
        )
        for (side in listOf("UP", "DOWN")) {
            val quote = state.quotes[side]
            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                SidePill(side)
                Box(Modifier.weight(1f))
                Text("ask ${Fmt.price(quote?.ask)}  bid ${Fmt.price(quote?.bid)}", style = Mono.body)
            }
        }
        KeyValueRow("Entry band (ask)", "${Fmt.price(state.nextMinAsk, 2)} – ${Fmt.price(state.maxAsk, 2)}")
        KeyValueRow("Cycle in this market", "${state.cycle} (${state.entries} buys)")
        state.reason?.let { KeyValueRow("Last decision", autoTradeReasonText(it)) }
    }
}

@Composable
private fun PositionCard(
    position: AutoTradePosition,
    busy: Boolean,
    onSell: () -> Unit,
) {
    ProCard(accent = pnlColor(position.pnl)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                Text("Open position", style = MaterialTheme.typography.titleMedium)
                if (position.pending) {
                    Text(
                        "Order in flight",
                        style = MaterialTheme.typography.bodySmall,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }
            }
            SidePill(position.side)
        }
        KeyValueRow("Entry price", Fmt.price(position.entryPrice))
        KeyValueRow("Shares", Fmt.num(position.shares, 2))
        KeyValueRow("Best bid", Fmt.price(position.bid))
        KeyValueRow("Live PnL", Fmt.signedUsd(position.pnl), valueColor = pnlColor(position.pnl))
        KeyValueRow("Target", Fmt.price(position.target, 2))
        OutlinedButton(
            onClick = onSell,
            enabled = !busy && !position.pending,
            modifier = Modifier.fillMaxWidth(),
        ) { Text("Sell now") }
    }
}

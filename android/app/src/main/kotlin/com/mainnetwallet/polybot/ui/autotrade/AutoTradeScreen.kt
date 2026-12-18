package com.mainnetwallet.polybot.ui.autotrade

import androidx.compose.foundation.background
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.selectable
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.material.icons.filled.Stop
import androidx.compose.material3.FilledIconButton
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButtonDefaults
import androidx.compose.material3.Surface
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.sp
import com.mainnetwallet.polybot.data.model.AutoTradeQuote
import com.mainnetwallet.polybot.data.model.AutoTradeStats
import com.mainnetwallet.polybot.data.model.AutoTradeTrades
import com.mainnetwallet.polybot.domain.Tone
import com.mainnetwallet.polybot.ui.components.Dot
import com.mainnetwallet.polybot.ui.components.Label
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
 * Auto Trade tab, split into sub-tabs: Live (the live market and the open position), Guards, Log (the decision
 * feed), History and Setup (the settings and Reset daily limit). Auto Trade's own Start/Stop button sits at the right
 * end of the tab row, just right of Setup, independent from the engine controls in the top bar. The page re-reads the
 * PC every second while it is on screen.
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
                AutoSubTabs(
                    selected = tab.ordinal,
                    positionOpen = state.position != null,
                    running = state.running,
                    busy = busy,
                    onSelect = { tab = AutoTab.entries[it] },
                    // Its own Start/Stop, independent from the engine controls in the top bar.
                    onToggleRun = {
                        host.tap()
                        if (state.running) {
                            perform { vm.stop() }
                        } else {
                            dialog = if (state.mode == Modes.LIVE) AutoDialog.StartLive else AutoDialog.StartPaper
                        }
                    },
                    modifier = Modifier.padding(start = Space.md, top = Space.sm, end = Space.md),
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
                                    HeaderCard(state = state, error = page.error)
                                }
                                item(key = "live") { LivePanel(state) }
                                page.trades?.let { trades -> item(key = "stats") { StatsRow(trades) } }
                                item(key = "quotes") { QuoteRow(state) }
                                item(key = "band") { BandCard(state) }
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
                                    onResetDaily = {
                                        host.tap()
                                        dialog = AutoDialog.ResetDaily
                                    },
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

/**
 * Pill-shaped sub-tab chips with Auto Trade's Start/Stop button at the far right, just right of Setup, so it shows
 * on every tab. Live to History scroll in the space that is left; Setup and the button stay pinned on the right. A
 * green dot on Live while a position is open.
 */
@Composable
private fun AutoSubTabs(
    selected: Int,
    positionOpen: Boolean,
    running: Boolean,
    busy: Boolean,
    onSelect: (Int) -> Unit,
    onToggleRun: () -> Unit,
    modifier: Modifier = Modifier,
) {
    val c = Poly.colors
    val scheme = MaterialTheme.colorScheme
    val setup = AutoTab.Setup.ordinal
    Row(
        modifier.fillMaxWidth(),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(4.dp),
    ) {
        Row(
            Modifier
                .weight(1f)
                .horizontalScroll(rememberScrollState()),
            horizontalArrangement = Arrangement.spacedBy(4.dp),
        ) {
            AutoTab.entries.forEachIndexed { index, item ->
                if (index != setup) {
                    SubTabChip(
                        label = item.label,
                        on = index == selected,
                        dot = item == AutoTab.Live && positionOpen,
                        onClick = { onSelect(index) },
                    )
                }
            }
        }
        SubTabChip(
            label = AutoTab.Setup.label,
            on = setup == selected,
            dot = false,
            onClick = { onSelect(setup) },
        )
        FilledIconButton(
            onClick = onToggleRun,
            enabled = !busy,
            modifier = Modifier.size(40.dp),
            colors = IconButtonDefaults.filledIconButtonColors(
                containerColor = if (running) scheme.error else c.up,
                contentColor = if (running) scheme.onError else scheme.onPrimary,
            ),
        ) {
            Icon(
                if (running) Icons.Filled.Stop else Icons.Filled.PlayArrow,
                contentDescription = if (running) "Stop Auto Trade" else "Start Auto Trade",
            )
        }
    }
}

@Composable
private fun SubTabChip(label: String, on: Boolean, dot: Boolean, onClick: () -> Unit) {
    val scheme = MaterialTheme.colorScheme
    Row(
        Modifier
            .clip(RoundedCornerShape(50))
            .background(if (on) scheme.primaryContainer else Color.Transparent)
            .selectable(selected = on, onClick = onClick, role = Role.Tab)
            .padding(horizontal = 12.dp, vertical = 8.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(6.dp),
    ) {
        Text(
            label,
            style = MaterialTheme.typography.labelLarge,
            fontWeight = if (on) FontWeight.SemiBold else FontWeight.Medium,
            color = if (on) scheme.onPrimaryContainer else scheme.onSurfaceVariant,
            maxLines = 1,
        )
        if (dot) Dot(Poly.colors.up)
    }
}

/** Compact status strip: name, status and mode. Start/Stop is in the tab row, Reset daily limit in Setup. */
@Composable
private fun HeaderCard(
    state: AutoTradeState,
    error: String?,
) {
    val c = Poly.colors
    val scheme = MaterialTheme.colorScheme
    val view = autoTradeStatusView(state.status, state.reason)
    ProCard(accent = if (state.running) c.up else null, contentPadding = Space.md, spacing = Space.xs) {
        Row(
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(Space.sm),
        ) {
            Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(Space.xs)) {
                Text("Auto Trade", style = MaterialTheme.typography.titleMedium)
                ToneChip(view.label, view.tone)
            }
            if (state.mode == Modes.LIVE) Pill("LIVE", c.live, c.liveContainer)
            else Pill("PAPER", scheme.onSurfaceVariant, scheme.surfaceVariant)
        }
        val problem = state.lastError ?: error
        if (problem != null) {
            Text(problem, style = MaterialTheme.typography.bodySmall, color = scheme.error)
        }
        if (autoTradeHasPosition(state.status) && !state.running) {
            Text(
                "Stopped: no new buys. The open position is still sold at the target or held to settlement.",
                style = MaterialTheme.typography.bodySmall,
                color = scheme.onSurfaceVariant,
            )
        }
    }
}

/** A ring that fills as the entry window runs down, with the time left in the middle. */
@Composable
private fun CountdownRing(
    progress: Float,
    color: Color,
    track: Color,
    label: String,
    modifier: Modifier = Modifier,
) {
    Box(modifier.size(104.dp), contentAlignment = Alignment.Center) {
        Canvas(Modifier.fillMaxSize()) {
            val stroke = 8.dp.toPx()
            val arcSize = Size(size.width - stroke, size.height - stroke)
            val topLeft = Offset(stroke / 2f, stroke / 2f)
            drawArc(
                color = track,
                startAngle = -90f,
                sweepAngle = 360f,
                useCenter = false,
                topLeft = topLeft,
                size = arcSize,
                style = Stroke(width = stroke),
            )
            drawArc(
                color = color,
                startAngle = -90f,
                sweepAngle = 360f * progress.coerceIn(0f, 1f),
                useCenter = false,
                topLeft = topLeft,
                size = arcSize,
                style = Stroke(width = stroke, cap = StrokeCap.Round),
            )
        }
        Column(horizontalAlignment = Alignment.CenterHorizontally) {
            Text(label, style = Mono.medium.copy(fontSize = 22.sp))
            Text("left", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
    }
}

@Composable
private fun LivePanel(state: AutoTradeState) {
    val c = Poly.colors
    val scheme = MaterialTheme.colorScheme
    val progress = autoTradeWindowProgress(state.secondsLeft, state.windowSeconds)
    ProCard {
        Row(
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(Space.lg),
        ) {
            CountdownRing(
                progress = progress,
                color = if (state.inWindow) c.ringStage else c.ringWaiting,
                track = scheme.surfaceVariant,
                label = state.secondsLeft?.let { Fmt.clock(it) } ?: "—",
            )
            Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(Space.xs)) {
                if (state.inWindow) ToneChip("Entry window open", Tone.Info)
                else ToneChip("Waiting for window", Tone.Neutral)
                Text(state.marketId?.let { Fmt.shortId(it) } ?: "No market yet", style = Mono.body)
                Text(
                    if (state.inWindow) "Last ${state.windowSeconds} s of the market"
                    else "Opens at ${state.windowSeconds} s left",
                    style = MaterialTheme.typography.bodySmall,
                    color = scheme.onSurfaceVariant,
                )
                state.reason?.let {
                    Text(
                        autoTradeReasonText(it),
                        style = MaterialTheme.typography.bodySmall,
                        color = scheme.onSurfaceVariant,
                    )
                }
            }
        }
    }
}

/** Today and All time side by side: PnL, win rate and buys. */
@Composable
private fun StatsRow(trades: AutoTradeTrades) {
    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(Space.sm)) {
        StatCard("Today", trades.today, Modifier.weight(1f))
        StatCard("All time", trades.allTime, Modifier.weight(1f))
    }
}

@Composable
private fun StatCard(title: String, stats: AutoTradeStats, modifier: Modifier = Modifier) {
    val scheme = MaterialTheme.colorScheme
    Surface(
        modifier = modifier,
        shape = MaterialTheme.shapes.large,
        color = scheme.surfaceContainer,
        border = BorderStroke(1.dp, scheme.outlineVariant.copy(alpha = 0.55f)),
    ) {
        Column(Modifier.padding(Space.md), verticalArrangement = Arrangement.spacedBy(2.dp)) {
            Label(title)
            Text(
                Fmt.signedUsd(stats.pnl),
                style = Mono.medium.copy(fontSize = 20.sp),
                color = pnlColor(stats.pnl),
            )
            Text("${Fmt.percent(stats.winRate, 0)} win rate", style = MaterialTheme.typography.bodySmall)
            Text(
                "${stats.wins} won / ${stats.losses} lost · ${stats.trades} buys",
                style = MaterialTheme.typography.bodySmall,
                color = scheme.onSurfaceVariant,
            )
        }
    }
}

/** UP and DOWN quotes as two tiles. */
@Composable
private fun QuoteRow(state: AutoTradeState) {
    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(Space.sm)) {
        QuoteTile("UP", state.quotes["UP"], Modifier.weight(1f))
        QuoteTile("DOWN", state.quotes["DOWN"], Modifier.weight(1f))
    }
}

@Composable
private fun QuoteTile(side: String, quote: AutoTradeQuote?, modifier: Modifier = Modifier) {
    val c = Poly.colors
    val scheme = MaterialTheme.colorScheme
    val accent = if (side == "UP") c.up else c.down
    Surface(
        modifier = modifier,
        shape = MaterialTheme.shapes.large,
        color = scheme.surfaceContainer,
        border = BorderStroke(1.dp, accent.copy(alpha = 0.45f)),
    ) {
        Column(Modifier.padding(Space.md), verticalArrangement = Arrangement.spacedBy(2.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                SidePill(side)
                Box(Modifier.weight(1f))
                Label("ask")
            }
            Text(Fmt.price(quote?.ask), style = Mono.large)
            Text("bid ${Fmt.price(quote?.bid)}", style = Mono.small, color = scheme.onSurfaceVariant)
        }
    }
}

/** The entry band on a 0 to 1 price track, with a marker where each side's ask is now. */
@Composable
private fun BandCard(state: AutoTradeState) {
    val c = Poly.colors
    val scheme = MaterialTheme.colorScheme
    val track = scheme.surfaceVariant
    val band = scheme.primary
    val upAsk = state.quotes["UP"]?.ask
    val downAsk = state.quotes["DOWN"]?.ask
    ProCard(spacing = Space.sm) {
        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
            Text(
                "Entry band (ask)",
                style = MaterialTheme.typography.bodyMedium,
                color = scheme.onSurfaceVariant,
                modifier = Modifier.weight(1f),
            )
            Text("${Fmt.price(state.nextMinAsk, 2)} – ${Fmt.price(state.maxAsk, 2)}", style = Mono.body)
        }
        Canvas(
            Modifier
                .fillMaxWidth()
                .height(16.dp),
        ) {
            val h = 8.dp.toPx()
            val top = (size.height - h) / 2f
            val radius = CornerRadius(h / 2f, h / 2f)
            drawRoundRect(
                color = track,
                topLeft = Offset(0f, top),
                size = Size(size.width, h),
                cornerRadius = radius,
            )
            val lo = state.nextMinAsk.coerceIn(0.0, 1.0).toFloat()
            val hi = state.maxAsk.coerceIn(0.0, 1.0).toFloat()
            if (hi > lo) {
                drawRoundRect(
                    color = band.copy(alpha = 0.5f),
                    topLeft = Offset(lo * size.width, top),
                    size = Size((hi - lo) * size.width, h),
                    cornerRadius = radius,
                )
            }
            if (upAsk != null) {
                drawCircle(
                    color = c.up,
                    radius = 6.dp.toPx(),
                    center = Offset(upAsk.coerceIn(0.0, 1.0).toFloat() * size.width, size.height / 2f),
                )
            }
            if (downAsk != null) {
                drawCircle(
                    color = c.down,
                    radius = 6.dp.toPx(),
                    center = Offset(downAsk.coerceIn(0.0, 1.0).toFloat() * size.width, size.height / 2f),
                )
            }
        }
        KeyValueRow("Cycle in this market", "${state.cycle} (${state.entries} buys)")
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

package com.mainnetwallet.polybot.ui.autotrade

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.KeyboardArrowDown
import androidx.compose.material.icons.filled.KeyboardArrowUp
import androidx.compose.material3.Button
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import com.mainnetwallet.polybot.data.ActionResult
import com.mainnetwallet.polybot.data.model.AutoTradeDecision
import com.mainnetwallet.polybot.data.model.AutoTradeSideMetrics
import com.mainnetwallet.polybot.data.model.AutoTradeState
import com.mainnetwallet.polybot.data.model.AutoTradeStats
import com.mainnetwallet.polybot.data.model.AutoTradeTradeRow
import com.mainnetwallet.polybot.data.model.AutoTradeTrades
import com.mainnetwallet.polybot.domain.AutoTradeSpec
import com.mainnetwallet.polybot.domain.Tone
import com.mainnetwallet.polybot.domain.autoTradeReasonText
import com.mainnetwallet.polybot.ui.Fmt
import com.mainnetwallet.polybot.ui.LocalUi
import com.mainnetwallet.polybot.ui.components.EmptyState
import com.mainnetwallet.polybot.ui.components.Label
import com.mainnetwallet.polybot.ui.components.ProCard
import com.mainnetwallet.polybot.ui.components.ProSectionHeader
import com.mainnetwallet.polybot.ui.components.SidePill
import com.mainnetwallet.polybot.ui.components.StatTile
import com.mainnetwallet.polybot.ui.components.ToneChip
import com.mainnetwallet.polybot.ui.components.pnlColor
import com.mainnetwallet.polybot.ui.safety.ConfirmDialog
import com.mainnetwallet.polybot.ui.theme.Mono
import com.mainnetwallet.polybot.ui.theme.Poly
import com.mainnetwallet.polybot.ui.theme.Space
import kotlinx.coroutines.launch
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonPrimitive

/** How many decisions and trades the page lists (the PC keeps more). */
private const val SHOWN_DECISIONS = 20
private const val SHOWN_TRADES = 20

private fun Map<String, JsonElement>?.number(key: String): Double? =
    (this?.get(key) as? JsonPrimitive)?.content?.toDoubleOrNull()

// ---- guards ------------------------------------------------------------------------------------------------------

private data class GuardLine(val label: String, val value: String, val blocked: Boolean, val note: String? = null)

private fun seconds(value: Double): String = Math.ceil(value).toInt().toString() + "s"

/** One line per guard of one side: its current value and whether it blocks a buy right now. */
private fun guardLines(m: AutoTradeSideMetrics, settings: Map<String, JsonElement>?): List<GuardLine> {
    fun vetoed(reason: String) = m.vetoes.contains(reason)
    val minHistory = settings.number("min_history_seconds") ?: 0.0
    val maxSpread = settings.number("max_spread")
    val minZ = settings.number("min_z")
    val spikeRatio = settings.number("vol_spike_ratio")
    return listOf(
        GuardLine(
            "Crash",
            if (m.crashBlockedS > 0) seconds(m.crashBlockedS) else "no sudden fall",
            m.crashBlockedS > 0 || vetoed("CRASH_GUARD"),
        ),
        GuardLine(
            "Flip",
            if (m.flipBlockedS > 0) seconds(m.flipBlockedS) else "no flip",
            m.flipBlockedS > 0 || vetoed("FLIP_GUARD"),
        ),
        GuardLine(
            "Jump",
            if (m.jumpBlockedS > 0) seconds(m.jumpBlockedS) else "no jump",
            m.jumpBlockedS > 0 || vetoed("JUMP_GUARD"),
        ),
        GuardLine(
            "Chop",
            "ER ${Fmt.num(m.er, 2)} · path ${Fmt.num(m.path, 3)} · ${m.swings} swings",
            vetoed("CHOP_GUARD"),
        ),
        GuardLine(
            "Spread",
            if (m.spread == null) "—" else Fmt.price(m.spread, 3),
            vetoed("SPREAD_TOO_WIDE"),
            if (maxSpread != null && maxSpread > 0) "max ${Fmt.price(maxSpread, 2)}" else "off",
        ),
        GuardLine(
            "BTC z-score",
            if (m.z == null) "no data" else Fmt.num(m.z, 2),
            vetoed("Z_TOO_LOW") || vetoed("NO_BTC_DATA"),
            if (minZ != null && minZ > 0) "min ${AutoTradeSpec.numText(minZ)}" else "off",
        ),
        GuardLine(
            "BTC vol ratio",
            if (m.sigmaRatio == null) "—" else Fmt.num(m.sigmaRatio, 2),
            vetoed("VOL_SPIKE"),
            if (spikeRatio != null && spikeRatio > 0) "spike at ${AutoTradeSpec.numText(spikeRatio)}" else "off",
        ),
        GuardLine(
            "History",
            Fmt.num(m.historyS, 1) + "s",
            vetoed("NO_HISTORY") || m.historyS < minHistory,
            "needs ${AutoTradeSpec.numText(minHistory)}s",
        ),
        GuardLine(
            "Calm wait",
            if (vetoed("WAITING_CALM")) "waiting for calm" else "calm",
            vetoed("WAITING_CALM"),
        ),
    )
}

@Composable
fun GuardsCard(state: AutoTradeState, settings: Map<String, JsonElement>?) {
    val c = Poly.colors
    ProCard {
        ProSectionHeader("Guards", subtitle = "Live values of every filter; any BLOCKED one vetoes a buy")
        if (state.guards.isEmpty()) {
            EmptyState(
                title = "No guard data yet",
                hint = "Guard values appear while Auto Trade is running and a market is live.",
            )
        } else {
            for (side in listOf("UP", "DOWN")) {
                val metrics = state.guards[side] ?: continue
                Row(Modifier.fillMaxWidth().padding(top = Space.xs), verticalAlignment = Alignment.CenterVertically) {
                    SidePill(side)
                    Box(Modifier.weight(1f))
                    Text("${Fmt.price(metrics.ask)} / ${Fmt.price(metrics.bid)}", style = Mono.small)
                }
                guardLines(metrics, settings).forEach { line ->
                    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.Top) {
                        Column(Modifier.weight(1f)) {
                            Text(line.label, style = MaterialTheme.typography.bodyMedium)
                            if (line.note != null) {
                                Text(
                                    line.note,
                                    style = MaterialTheme.typography.bodySmall,
                                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                                )
                            }
                        }
                        Column(horizontalAlignment = Alignment.End) {
                            Text(line.value, style = Mono.small)
                            Text(
                                if (line.blocked) "BLOCKED" else "OK",
                                style = MaterialTheme.typography.labelSmall,
                                color = if (line.blocked) c.warn else c.up,
                            )
                        }
                    }
                }
                HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant.copy(alpha = 0.5f))
            }
        }
    }
}

// ---- decision feed -----------------------------------------------------------------------------------------------

@Composable
fun DecisionsCard(decisions: List<AutoTradeDecision>) {
    ProCard {
        ProSectionHeader("Decisions", subtitle = "Why Auto Trade bought or skipped (a row only when the reason changes)")
        if (decisions.isEmpty()) {
            EmptyState(title = "No decisions yet", hint = "Start Auto Trade and wait for the entry window.")
        } else {
            decisions.take(SHOWN_DECISIONS).forEach { d ->
                Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                    Text(Fmt.time(d.time), style = Mono.small, color = MaterialTheme.colorScheme.onSurfaceVariant)
                    Column(
                        Modifier
                            .weight(1f)
                            .padding(horizontal = Space.sm),
                    ) {
                        Text(autoTradeReasonText(d.reason), style = MaterialTheme.typography.bodyMedium)
                    }
                    if (d.side != null) SidePill(d.side)
                    if (d.ask != null) Text(" " + Fmt.price(d.ask), style = Mono.small)
                }
            }
        }
    }
}

// ---- trade history -----------------------------------------------------------------------------------------------

@Composable
private fun StatsColumn(title: String, stats: AutoTradeStats, modifier: Modifier = Modifier) {
    Column(modifier, verticalArrangement = Arrangement.spacedBy(Space.xs)) {
        Label(title)
        StatTile("PnL", Fmt.signedUsd(stats.pnl), valueColor = pnlColor(stats.pnl))
        StatTile("Win rate", Fmt.percent(stats.winRate, 0), hint = "${stats.wins} won / ${stats.losses} lost")
        StatTile("Buys", stats.trades.toString())
    }
}

@Composable
private fun TradeLine(row: AutoTradeTradeRow) {
    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
        Text(Fmt.time(row.time), style = Mono.small, color = MaterialTheme.colorScheme.onSurfaceVariant)
        Row(
            Modifier
                .weight(1f)
                .padding(horizontal = Space.sm),
            horizontalArrangement = Arrangement.spacedBy(Space.xs),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            SidePill(row.side)
            ToneChip(row.action, if (row.action == "BUY") Tone.Info else Tone.Neutral)
            if (row.result != null) ToneChip(row.result, if (row.result == "WIN") Tone.Up else Tone.Down)
        }
        Column(horizontalAlignment = Alignment.End) {
            Text("${Fmt.price(row.price)} × ${Fmt.num(row.shares, 2)}", style = Mono.small)
            if (row.pnl != null) Text(Fmt.signedUsd(row.pnl), style = Mono.small, color = pnlColor(row.pnl))
        }
    }
}

@Composable
fun HistoryCard(trades: AutoTradeTrades?) {
    ProCard {
        ProSectionHeader("Trade history", subtitle = "Auto Trade only (stages and one-tap are in Analytics)")
        if (trades == null) {
            Text("Loading…", color = MaterialTheme.colorScheme.onSurfaceVariant)
        } else {
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(Space.lg)) {
                StatsColumn("Today", trades.today, Modifier.weight(1f))
                StatsColumn("All time", trades.allTime, Modifier.weight(1f))
            }
            HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant.copy(alpha = 0.5f))
            if (trades.history.isEmpty()) {
                EmptyState(title = "No Auto Trade trades yet", hint = "Trades appear here once Auto Trade buys.")
            } else {
                trades.history.take(SHOWN_TRADES).forEach { TradeLine(it) }
            }
        }
    }
}

// ---- settings ----------------------------------------------------------------------------------------------------

@Composable
private fun FieldRow(
    field: AutoTradeSpec.Field,
    value: String,
    error: String?,
    onChange: (String) -> Unit,
) {
    if (field.kind == AutoTradeSpec.Kind.Bool) {
        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
            Text("Enabled", style = MaterialTheme.typography.bodyLarge, modifier = Modifier.weight(1f))
            Switch(checked = value == "true", onCheckedChange = { onChange(it.toString()) })
        }
    } else {
        val help = error ?: field.hint.ifBlank { null }
        OutlinedTextField(
            value = value,
            onValueChange = onChange,
            label = { Text(field.label) },
            supportingText = help?.let { { Text(it) } },
            isError = error != null,
            singleLine = true,
            textStyle = Mono.body,
            shape = MaterialTheme.shapes.medium,
            keyboardOptions = KeyboardOptions(
                keyboardType = if (field.kind == AutoTradeSpec.Kind.Int) KeyboardType.Number else KeyboardType.Decimal,
            ),
            modifier = Modifier.fillMaxWidth(),
        )
    }
}

/**
 * Every Auto Trade setting in groups, with the same validation as the PC (shown inline). Save sends only the
 * fields that changed; Reset asks first and restores the PC's defaults.
 */
@Composable
fun SettingsCard(
    saved: Map<String, JsonElement>?,
    onSave: suspend (Map<String, String>) -> ActionResult,
    onReset: suspend () -> ActionResult,
) {
    val host = LocalUi.current
    val scope = rememberCoroutineScope()
    var open by rememberSaveable { mutableStateOf("entry") }
    var busy by remember { mutableStateOf(false) }
    var confirmReset by remember { mutableStateOf(false) }
    // a new server copy (after Save or Reset) restarts the draft from it
    var draft by remember(saved) { mutableStateOf(AutoTradeSpec.toDraft(saved ?: emptyMap())) }

    ProCard {
        ProSectionHeader("Settings", subtitle = "Saved on the PC; the next evaluation uses them")
        if (saved == null) {
            Text("Loading…", color = MaterialTheme.colorScheme.onSurfaceVariant)
            return@ProCard
        }
        val errors = AutoTradeSpec.validate(draft)
        val dirty = AutoTradeSpec.diff(draft, saved).isNotEmpty()
        AutoTradeSpec.groups.forEach { group ->
            val expanded = open == group.id
            val groupHasError = group.fields.any { errors.containsKey(it.key) }
            Row(
                Modifier
                    .fillMaxWidth()
                    .clickable { open = if (expanded) "" else group.id }
                    .padding(vertical = Space.sm),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Text(
                    group.title,
                    style = MaterialTheme.typography.titleSmall,
                    fontWeight = FontWeight.SemiBold,
                    color = if (groupHasError) MaterialTheme.colorScheme.error else MaterialTheme.colorScheme.onSurface,
                    modifier = Modifier.weight(1f),
                )
                Icon(
                    if (expanded) Icons.Filled.KeyboardArrowUp else Icons.Filled.KeyboardArrowDown,
                    contentDescription = if (expanded) "Collapse" else "Expand",
                )
            }
            if (expanded) {
                Column(verticalArrangement = Arrangement.spacedBy(Space.sm)) {
                    if (group.note != null) {
                        Text(
                            group.note,
                            style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                        )
                    }
                    group.fields.forEach { field ->
                        FieldRow(
                            field = field,
                            value = draft[field.key].orEmpty(),
                            error = errors[field.key],
                            onChange = { text -> draft = draft + (field.key to text) },
                        )
                    }
                }
            }
            HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant.copy(alpha = 0.5f))
        }
        Button(
            onClick = {
                busy = true
                scope.launch {
                    val result = onSave(draft)
                    busy = false
                    host.report(result)
                }
            },
            enabled = !busy && dirty && errors.isEmpty(),
            modifier = Modifier.fillMaxWidth(),
        ) { Text("Save settings") }
        if (errors.isNotEmpty()) {
            Text(
                "Fix the highlighted fields to save.",
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.error,
            )
        }
        OutlinedButton(
            onClick = { confirmReset = true },
            enabled = !busy,
            modifier = Modifier.fillMaxWidth(),
        ) { Text("Reset to defaults") }
    }

    if (confirmReset) {
        ConfirmDialog(
            title = "Reset Auto Trade settings?",
            text = "Every Auto Trade setting goes back to the PC's defaults (.env values).",
            confirmLabel = "Reset",
            onConfirm = {
                scope.launch {
                    busy = true
                    val result = onReset()
                    busy = false
                    host.report(result)
                }
            },
            onDismiss = { confirmReset = false },
            destructive = true,
        )
    }
}

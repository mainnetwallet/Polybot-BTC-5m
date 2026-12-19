package com.mainnetwallet.polybot.ui.autotrade

import androidx.compose.foundation.clickable
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.IntrinsicSize
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.RoundedCornerShape
import com.mainnetwallet.polybot.ui.components.Dot
import com.mainnetwallet.polybot.ui.components.Pill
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
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import com.mainnetwallet.polybot.data.model.AutoTradeDecision
import com.mainnetwallet.polybot.data.model.AutoTradeSideMetrics
import com.mainnetwallet.polybot.data.model.AutoTradeState
import com.mainnetwallet.polybot.data.model.AutoTradeTradeRow
import com.mainnetwallet.polybot.data.model.AutoTradeTrades
import com.mainnetwallet.polybot.domain.AutoTradeSpec
import com.mainnetwallet.polybot.domain.Tone
import com.mainnetwallet.polybot.domain.autoTradeReasonText
import com.mainnetwallet.polybot.ui.Fmt
import com.mainnetwallet.polybot.ui.components.EmptyState
import com.mainnetwallet.polybot.ui.components.ProCard
import com.mainnetwallet.polybot.ui.components.ProSectionHeader
import com.mainnetwallet.polybot.ui.components.SidePill
import com.mainnetwallet.polybot.ui.components.ToneChip
import com.mainnetwallet.polybot.ui.components.pnlColor
import com.mainnetwallet.polybot.ui.safety.ConfirmDialog
import com.mainnetwallet.polybot.ui.theme.Mono
import com.mainnetwallet.polybot.ui.theme.Poly
import com.mainnetwallet.polybot.ui.theme.Space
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
    val minGap = settings.number("min_gap_usd")
    val spikeRatio = settings.number("vol_spike_ratio")
    val trendOn = (settings?.get("gap_trend_guard_enabled") as? JsonPrimitive)?.content == "true"
    val trendLookback = settings.number("gap_trend_lookback_seconds")
    val trendMinMove = settings.number("gap_trend_min_move_usd")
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
            // only its own reasons: NO_BTC_DATA is shared with the other BTC guards, so it is judged by this row's own value
            vetoed("Z_TOO_LOW") || (minZ != null && minZ > 0 && m.z == null),
            if (minZ != null && minZ > 0) {
                "min ${AutoTradeSpec.numText(minZ)}" +
                    (if (m.zGapNeeded != null) " · needs gap ≥ ${Fmt.num(m.zGapNeeded, 1)} USD now" else "")
            } else "off",
        ),
        GuardLine(
            "BTC gap",
            if (m.gap == null) "no data" else (if (m.gap > 0) "+" else "") + Fmt.num(m.gap, 2) + " USD",
            vetoed("GAP_TOO_SMALL") || (minGap != null && minGap > 0 && m.gap == null),
            if (minGap != null && minGap > 0) "min ${AutoTradeSpec.numText(minGap)} USD in this side's favour" else "off",
        ),
        GuardLine(
            "Gap trend",
            if (m.gapTrend == null) "no data" else (if (m.gapTrend > 0) "+" else "") + Fmt.num(m.gapTrend, 2) + " USD",
            vetoed("GAP_TREND_AGAINST") || (trendOn && m.gapTrend == null),
            if (trendOn) "${AutoTradeSpec.numText(trendLookback ?: 0.0)}s, min move ${AutoTradeSpec.numText(trendMinMove ?: 0.0)}" else "off",
        ),
        GuardLine(
            "BTC vol ratio",
            if (m.sigmaRatio == null) "—" else Fmt.num(m.sigmaRatio, 2),
            vetoed("VOL_SPIKE") || (spikeRatio != null && spikeRatio > 0 && m.sigmaRatio == null),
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
    val scheme = MaterialTheme.colorScheme
    if (state.guards.isEmpty()) {
        ProCard {
            ProSectionHeader("Guards", subtitle = "Live values of every filter; any BLOCKED one vetoes a buy")
            EmptyState(
                title = "No guard data yet",
                hint = "Guard values appear while Auto Trade is running and a market is live.",
            )
        }
        return
    }
    val sides = listOf("UP", "DOWN").filter { state.guards.containsKey(it) }
    val lines = sides.associateWith { side -> guardLines(state.guards.getValue(side), settings) }
    val vetoed = sides.filter { side -> lines.getValue(side).any { it.blocked } }
    val clear = sides.filter { it !in vetoed }
    val summary = when {
        vetoed.isEmpty() -> "All guards clear"
        clear.isEmpty() -> vetoed.joinToString(" and ") + " vetoed"
        else -> vetoed.joinToString(", ") + " vetoed, " + clear.joinToString(", ") + " clear"
    }
    Column(verticalArrangement = Arrangement.spacedBy(Space.sm)) {
        ProCard(accent = if (vetoed.isEmpty()) c.up else c.warn, spacing = Space.xs) {
            Text(summary, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold)
            Text(
                "Live values of every filter. Any blocked guard vetoes a buy.",
                style = MaterialTheme.typography.bodySmall,
                color = scheme.onSurfaceVariant,
            )
        }
        sides.forEach { side ->
            val metrics = state.guards.getValue(side)
            ProCard(spacing = Space.xs) {
                Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                    SidePill(side)
                    Box(Modifier.weight(1f))
                    Text("${Fmt.price(metrics.ask)} / ${Fmt.price(metrics.bid)}", style = Mono.small)
                }
                lines.getValue(side).forEach { line ->
                    HorizontalDivider(color = scheme.outlineVariant.copy(alpha = 0.5f))
                    Row(
                        Modifier
                            .fillMaxWidth()
                            .padding(vertical = Space.xs),
                        verticalAlignment = Alignment.Top,
                    ) {
                        Column(Modifier.weight(1f)) {
                            Text(line.label, style = MaterialTheme.typography.bodyMedium)
                            if (line.note != null) {
                                Text(
                                    line.note,
                                    style = MaterialTheme.typography.bodySmall,
                                    color = scheme.onSurfaceVariant,
                                )
                            }
                        }
                        Column(horizontalAlignment = Alignment.End, verticalArrangement = Arrangement.spacedBy(2.dp)) {
                            Text(line.value, style = Mono.small)
                            if (line.blocked) Pill("BLOCKED", c.warn, c.warnContainer)
                            else Pill("OK", c.up, c.upContainer)
                        }
                    }
                }
            }
        }
    }
}

// ---- decision feed -----------------------------------------------------------------------------------------------

@Composable
fun DecisionsCard(decisions: List<AutoTradeDecision>) {
    ProCard(spacing = 0.dp) {
        ProSectionHeader("Decisions", subtitle = "Why Auto Trade bought or skipped (a row only when the reason changes)")
        Spacer(Modifier.height(Space.md))
        if (decisions.isEmpty()) {
            EmptyState(title = "No decisions yet", hint = "Start Auto Trade and wait for the entry window.")
        } else {
            val shown = decisions.take(SHOWN_DECISIONS)
            shown.forEachIndexed { index, d -> DecisionRow(d, last = index == shown.lastIndex) }
        }
    }
}

/** One decision on a vertical timeline: a coloured dot and line, the time, the reason and the side with its ask. */
@Composable
private fun DecisionRow(d: AutoTradeDecision, last: Boolean) {
    val c = Poly.colors
    val scheme = MaterialTheme.colorScheme
    val dot = when (d.reason) {
        "OK_BUY", "TAKE_PROFIT" -> c.up
        "STOP_LOSS" -> c.down
        "OUTSIDE_WINDOW", "AUTOTRADE_STOPPED", "SLOT_BUSY" -> scheme.onSurfaceVariant
        else -> c.warn
    }
    Row(
        Modifier
            .fillMaxWidth()
            .height(IntrinsicSize.Min),
        horizontalArrangement = Arrangement.spacedBy(Space.md),
    ) {
        Column(Modifier.fillMaxHeight(), horizontalAlignment = Alignment.CenterHorizontally) {
            Box(Modifier.padding(top = 5.dp)) { Dot(dot, size = 10.dp) }
            if (!last) {
                Box(
                    Modifier
                        .weight(1f)
                        .width(1.dp)
                        .background(scheme.outlineVariant),
                )
            }
        }
        Column(
            Modifier
                .weight(1f)
                .padding(bottom = Space.md),
            verticalArrangement = Arrangement.spacedBy(2.dp),
        ) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(
                    Fmt.time(d.time),
                    style = Mono.small,
                    color = scheme.onSurfaceVariant,
                    modifier = Modifier.weight(1f),
                )
                if (d.side != null) SidePill(d.side)
                if (d.ask != null) Text(" " + Fmt.price(d.ask), style = Mono.small)
            }
            Text(autoTradeReasonText(d.reason), style = MaterialTheme.typography.bodyMedium)
        }
    }
}

// ---- trade history -----------------------------------------------------------------------------------------------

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
        ProSectionHeader("Trades", subtitle = "Auto Trade only. Today and All time are on the Live tab.")
        if (trades == null) {
            Text("Loading…", color = MaterialTheme.colorScheme.onSurfaceVariant)
        } else {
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
 * fields that changed; Reset asks first and restores the PC's defaults. Reset daily limit sits right under the header.
 */
@Composable
fun SettingsCard(
    saved: Map<String, JsonElement>?,
    draft: Map<String, String>,
    onDraftChange: (Map<String, String>) -> Unit,
    busy: Boolean,
    onResetDaily: () -> Unit,
    onSave: () -> Unit,
    onReset: () -> Unit,
) {
    var open by rememberSaveable { mutableStateOf("entry") }
    var confirmReset by remember { mutableStateOf(false) }

    ProCard {
        ProSectionHeader("Settings", subtitle = "Saved on the PC; the next evaluation uses them")
        TextButton(onClick = onResetDaily, enabled = !busy) { Text("Reset daily limit") }
        if (saved == null) {
            Text("Loading…", color = MaterialTheme.colorScheme.onSurfaceVariant)
            return@ProCard
        }
        val errors = AutoTradeSpec.validate(draft)
        val dirty = AutoTradeSpec.diff(draft, saved).isNotEmpty()
        AutoTradeSpec.groups.forEach { group ->
            val expanded = open == group.id
            val groupHasError = group.fields.any { errors.containsKey(it.key) }
            // The group's on/off flag becomes a switch in its header instead of an "Enabled" row inside.
            val flag = group.fields.firstOrNull { it.kind == AutoTradeSpec.Kind.Bool }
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
                if (flag != null) {
                    Switch(
                        checked = draft[flag.key] == "true",
                        onCheckedChange = { onDraftChange(draft + (flag.key to it.toString())) },
                        modifier = Modifier.padding(end = Space.sm),
                    )
                }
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
                    group.fields.filter { it !== flag }.forEach { field ->
                        FieldRow(
                            field = field,
                            value = draft[field.key].orEmpty(),
                            error = errors[field.key],
                            onChange = { text -> onDraftChange(draft + (field.key to text)) },
                        )
                    }
                }
            }
            HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant.copy(alpha = 0.5f))
        }
        Button(
            onClick = onSave,
            enabled = !busy && dirty && errors.isEmpty(),
            shape = RoundedCornerShape(50),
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
            shape = RoundedCornerShape(50),
            modifier = Modifier.fillMaxWidth(),
        ) { Text("Reset to defaults") }
    }

    if (confirmReset) {
        ConfirmDialog(
            title = "Reset Auto Trade settings?",
            text = "Every Auto Trade setting goes back to the PC's defaults (.env values).",
            confirmLabel = "Reset",
            onConfirm = onReset,
            onDismiss = { confirmReset = false },
            destructive = true,
        )
    }
}

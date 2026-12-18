package com.mainnetwallet.polybot.ui.main

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.RowScope
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Badge
import androidx.compose.material3.BadgedBox
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.mainnetwallet.polybot.ui.theme.Poly

/**
 * Bottom navigation as a floating dock: a rounded bar inset from the screen edges. The open tab expands into a
 * filled pill with its icon and label, the other tabs show only their icon, and an amber dot marks a tab that
 * needs attention.
 */
@Composable
fun PolyBottomBar(
    route: String?,
    attention: Set<Dest>,
    onSelect: (Dest) -> Unit,
    modifier: Modifier = Modifier,
) {
    val scheme = MaterialTheme.colorScheme
    Box(
        modifier = modifier
            .fillMaxWidth()
            .background(scheme.surface)
            .navigationBarsPadding()
            .padding(horizontal = 14.dp, vertical = 10.dp),
    ) {
        Surface(
            modifier = Modifier.fillMaxWidth(),
            shape = RoundedCornerShape(50),
            color = scheme.surfaceContainerHigh,
            border = BorderStroke(1.dp, scheme.outlineVariant.copy(alpha = 0.6f)),
        ) {
            Row(
                modifier = Modifier.padding(6.dp),
                horizontalArrangement = Arrangement.spacedBy(2.dp),
                verticalAlignment = Alignment.CenterVertically,
            ) {
                Dest.entries.forEach { dest ->
                    DockItem(
                        dest = dest,
                        selected = route == dest.route,
                        attention = dest in attention,
                        onClick = { onSelect(dest) },
                    )
                }
            }
        }
    }
}

@Composable
private fun RowScope.DockItem(
    dest: Dest,
    selected: Boolean,
    attention: Boolean,
    onClick: () -> Unit,
) {
    val scheme = MaterialTheme.colorScheme
    val tint = if (selected) scheme.onPrimary else scheme.onSurfaceVariant
    // The open tab takes the space that is left; the others are fixed 40dp round targets.
    val sizing = if (selected) Modifier.weight(1f).height(40.dp) else Modifier.size(40.dp)
    Row(
        modifier = sizing
            .clip(RoundedCornerShape(50))
            .background(if (selected) scheme.primary else Color.Transparent)
            .selectable(selected = selected, onClick = onClick, role = Role.Tab),
        horizontalArrangement = Arrangement.spacedBy(6.dp, Alignment.CenterHorizontally),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        BadgedBox(
            badge = {
                if (attention) Badge(containerColor = Poly.colors.warn)
            },
        ) {
            Icon(
                if (selected) dest.selectedIcon else dest.icon,
                contentDescription = dest.label,
                tint = tint,
            )
        }
        if (selected) {
            Text(
                dest.label,
                style = MaterialTheme.typography.labelLarge,
                fontWeight = FontWeight.SemiBold,
                color = tint,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
        }
    }
}

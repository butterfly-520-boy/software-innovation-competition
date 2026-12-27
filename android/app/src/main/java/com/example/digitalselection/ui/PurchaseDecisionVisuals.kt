package com.example.digitalselection.ui

import androidx.compose.animation.animateContentSize
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.luminance
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.example.digitalselection.model.Alternative
import com.example.digitalselection.model.EvidenceRef
import com.example.digitalselection.model.PurchaseDimension
import com.example.digitalselection.model.Value
import com.example.digitalselection.model.measuredDuration

@Composable
internal fun PurchaseComparison(
    dimensions: List<PurchaseDimension>,
    preferred: String?,
    alternatives: List<Alternative>,
    showEvidence: (List<EvidenceRef>) -> Unit,
    focusLabel: String,
) {
    if (dimensions.isEmpty()) return
    val colors = MaterialTheme.colorScheme
    val first = dimensions.firstOrNull { it.id == preferred } ?: dimensions.first()
    var chosen by remember(dimensions, preferred) { mutableStateOf(first.id) }
    val chart = dimensions.first { it.id == chosen }
    val benchmark = chart.displayMode == "benchmark"
    if (chart.points.isEmpty()) return
    val minimum = chart.points.minOf { it.value }
    val maximum = chart.points.maxOf { it.value }
    val margin = (maximum - minimum) * .15
    val scale = plotScale(
        if (minimum >= 0.0) (minimum - margin).coerceAtLeast(0.0) else minimum - margin,
        maximum + margin,
    )
    val light = colors.surface.luminance() > .45f
    val palette = if (light) listOf(Color(0xff136956), Color(0xff98501e), Color(0xff4b5d99), Color(0xff9c4267))
        else listOf(Color(0xff67d7af), Color(0xffffba7b), Color(0xffaebdff), Color(0xffef9fc5))

    Surface(
        Modifier.fillMaxWidth().testTag("purchase_dimension_chart"),
        color = colors.surface,
        shape = RoundedCornerShape(18.dp),
        border = androidx.compose.foundation.BorderStroke(1.dp, colors.outlineVariant),
    ) {
        Column(Modifier.padding(16.dp).animateContentSize(), verticalArrangement = Arrangement.spacedBy(12.dp)) {
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(3.dp)) {
                    Text(if (benchmark) "整机实测" else "${focusLabel}对照",
                        style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold)
                    Text(chart.metric, style = MaterialTheme.typography.bodySmall, color = colors.onSurfaceVariant)
                }
                if (dimensions.size > 1) {
                    var open by remember { mutableStateOf(false) }
                    Box {
                        TextButton(onClick = { open = true }) { Text("切换指标 ▾") }
                        DropdownMenu(expanded = open, onDismissRequest = { open = false }) {
                            dimensions.forEach { axis ->
                                DropdownMenuItem(text = { Text(axis.metric) }, onClick = { chosen = axis.id; open = false })
                            }
                        }
                    }
                }
            }
            if (benchmark) {
                Text("记录相差 " + measuredDuration(Value.Number(chart.gap.substringBefore(' ').toDoubleOrNull() ?: 0.0, "min")),
                    color = colors.primary, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold)
            } else {
                Text(if (chart.winnerId == null) "前两名并列"
                    else if (chart.points.size > 2) "前两名相差 ${chart.gap}" else "相差 ${chart.gap}",
                    color = colors.primary, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold)
            }
            val axisPadding = 12.dp
            Text(if (benchmark) "样机记录 · ${chart.unit}" else
                (if (chart.largerIsBetter) "越高越好" else "越低越好") + " · ${chart.unit}",
                style = MaterialTheme.typography.labelMedium, color = colors.onSurfaceVariant)
            chart.points.forEachIndexed { index, point ->
                val ordinal = alternatives.indexOfFirst { it.id == point.alternativeId }.takeIf { it >= 0 } ?: index
                val tint = palette[ordinal % palette.size]
                Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(7.dp))
                    .clickable(onClickLabel = "查看${point.label}的证据") { showEvidence(listOf(point.ref)) }
                    .heightIn(min = 48.dp).padding(vertical = 4.dp), verticalArrangement = Arrangement.spacedBy(3.dp)) {
                    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(7.dp)) {
                        Text(point.label, Modifier.weight(1f), style = MaterialTheme.typography.labelLarge)
                        Text(if (benchmark) measuredDuration(Value.Number(point.value, "min")) else point.display,
                            style = MaterialTheme.typography.titleSmall, color = tint, fontWeight = FontWeight.Bold)
                        Text("›", color = colors.onSurfaceVariant)
                    }
                    Canvas(Modifier.fillMaxWidth().padding(horizontal = axisPadding).height(19.dp)) {
                        val y = size.height / 2
                        drawLine(colors.outlineVariant, Offset(0f, y), Offset(size.width, y), 1.dp.toPx())
                        scale.ticks.forEach { tick ->
                            val x = size.width * scale.proportion(tick)
                            drawLine(colors.outlineVariant, Offset(x, y - 3.dp.toPx()),
                                Offset(x, y + 3.dp.toPx()), 1.dp.toPx())
                        }
                        val pointCenter = Offset(size.width * scale.proportion(point.value), y)
                        drawCircle(tint.copy(alpha = .23f), 8.dp.toPx(), pointCenter)
                        drawCircle(tint, 4.5.dp.toPx(), pointCenter)
                    }
                    point.context?.let { Text(it, style = MaterialTheme.typography.labelMedium, color = colors.onSurfaceVariant) }
                }
            }
            // The endpoint labels establish a common numerical scale across every row.
            Row(Modifier.fillMaxWidth().padding(horizontal = axisPadding), horizontalArrangement = Arrangement.SpaceBetween) {
                listOf(scale.start, (scale.start + scale.end) / 2, scale.end).forEach { value ->
                    Text(axisText(value), style = MaterialTheme.typography.labelSmall, color = colors.onSurfaceVariant)
                }
            }
            chart.note?.let { Text(it, style = MaterialTheme.typography.bodySmall, color = colors.onSurfaceVariant) }
        }
    }
}

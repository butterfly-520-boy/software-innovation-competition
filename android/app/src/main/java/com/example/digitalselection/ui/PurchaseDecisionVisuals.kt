package com.example.digitalselection.ui

import androidx.compose.animation.animateContentSize
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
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
    val maximum = chart.points.maxOf { it.value }.coerceAtLeast(1.0)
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
                    Text(if (benchmark) "实测并排" else "${focusLabel}数据对照",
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
                Text(if (chart.winnerId == null) "前两名并列" else "相差 ${chart.gap}",
                    color = colors.primary, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold)
            }
            chart.points.forEachIndexed { index, point ->
                val ordinal = alternatives.indexOfFirst { it.id == point.alternativeId }.takeIf { it >= 0 } ?: index
                val tint = palette[ordinal % palette.size]
                Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(7.dp))
                    .clickable(onClickLabel = "查看${point.label}的证据") { showEvidence(listOf(point.ref)) }
                    .padding(vertical = 5.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(7.dp)) {
                        Text(point.label, Modifier.weight(1f), style = MaterialTheme.typography.labelLarge)
                        Text(if (benchmark) measuredDuration(Value.Number(point.value, "min")) else point.display,
                            style = MaterialTheme.typography.titleSmall, color = tint, fontWeight = FontWeight.Bold)
                    }
                    Box(Modifier.fillMaxWidth().height(9.dp).clip(RoundedCornerShape(8.dp)).background(colors.surfaceContainerHigh)) {
                        Box(Modifier.fillMaxWidth((point.value / maximum).toFloat().coerceIn(0f, 1f))
                            .fillMaxHeight().background(tint))
                    }
                    point.context?.let { Text(it, style = MaterialTheme.typography.labelMedium, color = colors.onSurfaceVariant) }
                }
            }
            chart.note?.let { Text(it, style = MaterialTheme.typography.bodySmall, color = colors.onSurfaceVariant) }
        }
    }
}

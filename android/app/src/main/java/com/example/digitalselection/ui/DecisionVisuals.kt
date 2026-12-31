package com.example.digitalselection.ui

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.*
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import java.math.MathContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.example.digitalselection.model.*
import com.example.digitalselection.shopping.canCheckJdPhone
import com.example.digitalselection.shopping.memorySpec

@Composable
internal fun EvidenceCoverage(report: EvidenceAuditReport, onOpen: () -> Unit) {
    // Each group counts once. The denominator and legend are derived from the same grouping.
    val verified = report.groups.count { it.records.isNotEmpty() && it.missing.isEmpty() && it.status in setOf("comparable", "normalized") }
    val incomplete = report.groups.count { it.status == "missing" || it.missing.isNotEmpty() }
    val remaining = report.groups.size - verified - incomplete
    if (report.groups.isEmpty()) return
    val scheme = MaterialTheme.colorScheme
    val counts = listOf(verified, incomplete, remaining)
    val colors = listOf(scheme.primary, scheme.tertiary, scheme.outline)
    val labels = listOf("可比", "缺资料", "隔离或待核对")
    Surface(
        onClick = onOpen, modifier = Modifier.fillMaxWidth().testTag("evidence_coverage_chart"),
        color = scheme.surface, shape = RoundedCornerShape(18.dp)
    ) {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
            Text("证据覆盖 · ${report.groups.size} 组", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold)
            Surface(shape = RoundedCornerShape(9.dp)) {
                Row(Modifier.fillMaxWidth().height(12.dp)) {
                    counts.forEachIndexed { index, count ->
                        if (count > 0) Surface(Modifier.weight(count.toFloat()).fillMaxHeight(), color = colors[index]) {}
                    }
                }
            }
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                labels.forEachIndexed { index, label ->
                    Column(Modifier.weight(1f)) {
                        Text(counts[index].toString(), color = colors[index], style = MaterialTheme.typography.titleLarge)
                        Text(label, style = MaterialTheme.typography.labelMedium)
                    }
                }
            }
        }
    }
}

@Composable
internal fun PhoneMemoryComparison(state: AnalysisState, onEvidence: (List<EvidenceRef>) -> Unit) {
    val result = state.result ?: return
    val capacities = result.blocks.filterIsInstance<ResultBlock.Matrix>().flatMap { it.rows }
        .filter { it.capabilityId == "ram_gb" || it.capabilityId == "storage_gb" }.associateBy { it.capabilityId }
    val configured = capacities.values.flatMap { it.cells }
        .filter { it.value is Value.Number || it.value is Value.Text }.map { it.alternativeId }.toSet()
    val products = result.alternatives.filter { it.id in configured || canCheckJdPhone(it.label) }
    if (products.isEmpty()) return
    val rows = listOf("ram_gb" to "运行内存", "storage_gb" to "机身存储").map { (field, label) ->
        val cells = products.map { item ->
            val existing = capacities[field]?.cells?.firstOrNull { it.alternativeId == item.id }
            val reason = (existing?.value as? Value.Missing)?.reason.orEmpty()
            val observed = if ((existing == null || existing.value is Value.Missing) &&
                "冲突" !in reason && "不一致" !in reason) {
                state.observedJdPrices[item.id]?.takeIf { result.acceptsObservation(item, it.title) }?.let {
                    val spec = memorySpec(it.title)
                    if (field == "storage_gb") spec.storage else spec.ram
                }
            } else null
            if (observed != null) Datum(item.id, Value.Text("${storageLabel(observed, field == "storage_gb")} · 京东记录"), Basis(null, emptyList()))
            else existing ?: Datum(item.id, Value.Missing("来源未披露"), Basis(null, emptyList()))
        }
        MatrixRow(label, cells, field)
    }
    ConfigurationGrid(ResultBlock.Matrix("phone_memory_comparison", "内存与存储", rows),
        result.copy(alternatives = products), onEvidence)
}

private fun storageLabel(gb: Int, storage: Boolean): String =
    if (storage && gb >= 1024 && gb % 1024 == 0) "${gb / 1024} TB" else "$gb GB"

@Composable
internal fun ConfigurationGrid(block: ResultBlock.Matrix, result: AnalysisResult, onEvidence: (List<EvidenceRef>) -> Unit) {
    val cellsWidth = 128.dp
    // Left-hand labels stay fixed while the user scrolls across product columns.
    val scheme = MaterialTheme.colorScheme
    Card(colors = CardDefaults.cardColors(containerColor = scheme.surface), modifier = Modifier.testTag("configuration_grid")) {
        Column(Modifier.fillMaxWidth().padding(14.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            Text(block.title, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold)
            Row {
                Column(Modifier.width(94.dp)) {
                    GridCell(if (block.id == "professional_evidence_coverage") "证据类型" else "配置项", scheme.surfaceContainer, 52)
                    block.rows.forEach { GridCell(it.label, scheme.surfaceContainerLow, 58) }
                }
                Column(Modifier.weight(1f).horizontalScroll(rememberScrollState())) {
                    Row {
                        result.alternatives.forEach { alternative ->
                            Box(Modifier.width(cellsWidth)) { GridCell(alternative.label, scheme.primaryContainer, 52) }
                        }
                    }
                    block.rows.forEach { row ->
                        val differs = row.cells.map { it.value }.filterNot { it is Value.Missing }.distinct().size > 1
                        Row {
                            result.alternatives.forEach { alternative ->
                                val datum = row.cells.firstOrNull { it.alternativeId == alternative.id }
                                val value = datum?.value
                                val refs = datum?.basis?.refs.orEmpty()
                                val color = when {
                                    value == null || value is Value.Missing -> scheme.surfaceContainer
                                    differs -> scheme.secondaryContainer
                                    else -> scheme.surface
                                }
                                Box(Modifier.width(cellsWidth)) {
                                    val capacity = if (row.capabilityId in setOf("ram_gb", "storage_gb"))
                                        (value as? Value.Text)?.text?.toIntOrNull() else null
                                    GridCell(capacity?.let { storageLabel(it, row.capabilityId == "storage_gb") } ?: value?.display() ?: "暂无资料", color, 58,
                                        detail = if (datum?.basis?.method == "ifixit_model_ram") "iFixit 机型参考" else (value as? Value.Missing)?.reason,
                                        onOpen = if (refs.isEmpty()) null else {{ onEvidence(refs) }})
                                }
                            }
                        }
                    }
                }
            }
            Text(if (block.id == "professional_evidence_coverage") "按已核实的不同指标计数，不是产品得分。缺少独立实测不会用厂商标称补齐；点单元格可看原文。"
                else if (block.id == "phone_memory_comparison") "运行内存与机身存储是两项规格。点有来源的数字可核查。"
                else "对比色标出不同配置。点有来源的单元格可核查原文。", style = MaterialTheme.typography.bodySmall,
                color = scheme.onSurfaceVariant)
        }
    }
}

@Composable
private fun GridCell(text: String, color: androidx.compose.ui.graphics.Color, height: Int, detail: String? = null, onOpen: (() -> Unit)? = null) {
    val modifier = Modifier.fillMaxWidth().height(height.dp).padding(end = 3.dp, bottom = 3.dp)
    val content: @Composable () -> Unit = {
        Column(Modifier.padding(horizontal = 8.dp), verticalArrangement = Arrangement.Center) {
            Text(text, style = MaterialTheme.typography.labelMedium, maxLines = if (detail == null) 2 else 1, overflow = TextOverflow.Ellipsis)
            detail?.let { Text(it, style = MaterialTheme.typography.labelSmall, maxLines = 1, overflow = TextOverflow.Ellipsis) }
        }
    }
    val shape = RoundedCornerShape(8.dp)
    if (onOpen == null) Surface(modifier, shape = shape, color = color, content = content)
    else Surface(onClick = onOpen, modifier = modifier, shape = shape, color = color, content = content)
}

@Composable
internal fun BudgetPositionChart(quotes: List<PriceQuote>, budget: String?, result: AnalysisResult,
                                 now: java.time.Instant, onEvidence: (List<EvidenceRef>) -> Unit) {
    val limit = budget?.toBigDecimalOrNull()?.takeIf { it.signum() > 0 } ?: return
    val rows = quotes.filter {
        it.currency == "CNY" && it.quoteKind == "public_listing" && it.blockReason(now) == null &&
            result.alternatives.any { option -> option.productId == it.productId && !it.conflictsWith(result, option) }
    }.take(6)
    if (rows.isEmpty()) return
    val scale = maxOf(limit, rows.maxOf { it.amount })
    val colors = MaterialTheme.colorScheme
    Card(Modifier.fillMaxWidth().testTag("budget_position_chart")) {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
            Text("网页标价距预算", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold)
            Text("预算 ¥${limit.stripTrailingZeros().toPlainString()} · 蓝线为预算上限",
                style = MaterialTheme.typography.bodySmall)
            rows.forEach { quote ->
                val difference = quote.amount.subtract(limit)
                val delta = difference.abs().stripTrailingZeros().toPlainString()
                val label = result.alternatives.firstOrNull { it.productId == quote.productId }?.label
                    ?: quote.sku ?: quote.seller ?: "网页标价"
                val color = if (difference.signum() > 0) colors.tertiary else colors.primary
                val value = quote.amount.stripTrailingZeros().toPlainString()
                val compare = when (difference.signum()) {
                    1 -> "超出 ¥$delta"
                    -1 -> "余 ¥$delta"
                    else -> "与预算相等"
                }
                Column(Modifier.fillMaxWidth().clickable(enabled = quote.refs.isNotEmpty()) { onEvidence(quote.refs) },
                    verticalArrangement = Arrangement.spacedBy(4.dp)) {
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
                        Text(label, Modifier.weight(1f), maxLines = 2, style = MaterialTheme.typography.labelLarge)
                        Text("¥$value", style = MaterialTheme.typography.labelLarge)
                    }
                    Canvas(Modifier.fillMaxWidth().height(12.dp)) {
                        val bar = quote.amount.divide(scale, MathContext.DECIMAL64).toFloat().coerceIn(0f, 1f) * size.width
                        val line = (limit.divide(scale, MathContext.DECIMAL64).toFloat() * size.width).coerceIn(0f, (size.width - 1f).coerceAtLeast(0f))
                        drawRoundRect(colors.surfaceVariant, cornerRadius = CornerRadius(size.height / 2))
                        drawRoundRect(color.copy(alpha = .65f), size = Size(bar, size.height), cornerRadius = CornerRadius(size.height / 2))
                        drawLine(colors.primary, Offset(line, 0f), Offset(line, size.height), strokeWidth = 2.dp.toPx())
                    }
                    Text(compare, color = color, style = MaterialTheme.typography.bodySmall)
                }
            }
            Text("仅显示近期人民币网页标价，结算条件按原页核对。", style = MaterialTheme.typography.bodySmall)
        }
    }
}

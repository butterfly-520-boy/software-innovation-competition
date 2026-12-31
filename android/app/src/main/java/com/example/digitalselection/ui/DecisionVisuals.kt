package com.example.digitalselection.ui

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import java.math.MathContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.heading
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

@OptIn(ExperimentalLayoutApi::class)
@Composable
internal fun ConfigurationGrid(block: ResultBlock.Matrix, result: AnalysisResult, onEvidence: (List<EvidenceRef>) -> Unit) {
    val compact = LocalDensity.current.fontScale >= 1.3f || LocalConfiguration.current.screenWidthDp in 1..340
    var cardsOverride by rememberSaveable(block.id,result.id) { mutableStateOf<Boolean?>(null) }
    val cards = cardsOverride ?: compact
    val cellsWidth = 144.dp
    val scheme = MaterialTheme.colorScheme
    val byRow = remember(block.rows) { block.rows.map { row -> row.cells.associateBy { it.alternativeId } } }
    Card(colors = CardDefaults.cardColors(containerColor = scheme.surface), modifier = Modifier.testTag("configuration_grid")) {
        Column(Modifier.fillMaxWidth().padding(14.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            Text(block.title, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold)
            FlowRow(horizontalArrangement=Arrangement.spacedBy(8.dp)) {
                FilterChip(selected=!cards,onClick={cardsOverride=false},label={Text("对照表")},modifier=Modifier.testTag("configuration_table_${block.id}"))
                FilterChip(selected=cards,onClick={cardsOverride=true},label={Text("逐项阅读")},modifier=Modifier.testTag("configuration_read_${block.id}"))
            }
            if (cards) {
                // No fixed cell height or truncation: values, conditions and
                // missing reasons remain visible at large font sizes.
                block.rows.forEachIndexed { index,row ->
                    HorizontalDivider()
                    Text(row.label, fontWeight=FontWeight.SemiBold, style=MaterialTheme.typography.titleSmall,
                        modifier=Modifier.semantics { heading() })
                    result.alternatives.forEach { alternative ->
                        val datum=byRow[index][alternative.id]
                        val refs=datum?.basis?.refs.orEmpty()
                        val (text,detail)=configurationReading(row,datum)
                        Column(Modifier.fillMaxWidth().testTag("configuration_read_${block.id}_${row.capabilityId}_${alternative.id}")
                            .heightIn(min=48.dp).padding(vertical=5.dp),verticalArrangement=Arrangement.spacedBy(3.dp)) {
                            Text(alternative.label,style=MaterialTheme.typography.labelLarge)
                            Text(text,style=MaterialTheme.typography.bodyMedium,fontWeight=FontWeight.SemiBold)
                            detail?.let { Text(it,style=MaterialTheme.typography.bodySmall) }
                            if(refs.isNotEmpty()) TextButton(onClick={onEvidence(refs)}) { Text("查看该项依据") }
                        }
                    }
                }
            } else Row {
                // Left-hand labels stay fixed across the scrollable product columns.
                Column(Modifier.width(94.dp)) {
                    GridCell(if (block.id == "professional_evidence_coverage") "证据类型" else "配置项", scheme.surfaceContainer, 58)
                    block.rows.forEach { GridCell(it.label, scheme.surfaceContainerLow, 64) }
                }
                Column(Modifier.weight(1f).horizontalScroll(rememberScrollState())) {
                    Row {
                        result.alternatives.forEach { alternative ->
                            Box(Modifier.width(cellsWidth)) { GridCell(alternative.label, scheme.primaryContainer, 58) }
                        }
                    }
                    block.rows.forEachIndexed { index,row ->
                        val differs = row.cells.map { it.value }.filterNot { it is Value.Missing }.distinct().size > 1
                        Row {
                            result.alternatives.forEach { alternative ->
                                val datum = byRow[index][alternative.id]
                                val value = datum?.value
                                val refs = datum?.basis?.refs.orEmpty()
                                val color = when {
                                    value == null || value is Value.Missing -> scheme.surfaceContainer
                                    differs -> scheme.secondaryContainer
                                    else -> scheme.surface
                                }
                                val (text,detail)=configurationReading(row,datum)
                                Box(Modifier.width(cellsWidth)) {
                                    GridCell(text,color,64,detail,
                                        spoken="${row.label}，${alternative.label}，$text"+(detail?.let { "，$it" } ?: ""),
                                        onOpen=if (refs.isEmpty()) null else {{onEvidence(refs)}})
                                }
                            }
                        }
                    }
                }
            }
            Text(if (block.id == "professional_evidence_coverage") "按已核实的不同指标计数，不是产品得分。缺少独立实测不会用厂商标称补齐；点单元格可看原文。"
                else if (block.id == "phone_memory_comparison") "运行内存与机身存储是两项规格。点有来源的数字可核查。"
                else "对比色标出不同配置，并不代表优劣。点有来源的单元格可核查原文；逐项阅读可显示完整信息。", style = MaterialTheme.typography.bodySmall,
                color = scheme.onSurfaceVariant)
        }
    }
}

internal fun configurationReading(row:MatrixRow,datum:Datum?):Pair<String,String?> {
    val value=datum?.value
    val capacity=if(row.capabilityId in setOf("ram_gb","storage_gb"))
        (value as? Value.Text)?.text?.toIntOrNull() else null
    val text=capacity?.let { storageLabel(it,row.capabilityId=="storage_gb") } ?: value?.display() ?: "暂无资料"
    val detail=if(datum?.basis?.method=="ifixit_model_ram") "iFixit 机型参考" else (value as? Value.Missing)?.reason
    return text to detail
}

@Composable
private fun GridCell(text: String, color: androidx.compose.ui.graphics.Color, height: Int, detail: String? = null, spoken: String? = null, onOpen: (() -> Unit)? = null) {
    val modifier = Modifier.fillMaxWidth().height(height.dp).padding(end = 3.dp, bottom = 3.dp)
        .then(if(spoken!=null) Modifier.semantics { contentDescription=spoken } else Modifier)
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

internal fun budgetPlotRows(quotes:List<PriceQuote>,result:AnalysisResult,now:java.time.Instant):List<Pair<PriceQuote,Alternative>> {
    return quotes.mapNotNull { quote ->
        if (quote.currency!="CNY" || quote.quoteKind!="public_listing" || quote.blockReason(now)!=null ||
            quote.refs.isEmpty() || !result.declaredEvidence.containsAll(quote.refs)) return@mapNotNull null
        val matches=result.alternatives.filter { it.productId==quote.productId && !quote.conflictsWith(result,it) }
        if(matches.size!=1) null else quote to matches.single()
    }
}

@Composable
internal fun BudgetPositionChart(quotes: List<PriceQuote>, budget: String?, result: AnalysisResult,
                                 now: java.time.Instant, onEvidence: (List<EvidenceRef>) -> Unit) {
    val limit = budget?.toBigDecimalOrNull()?.takeIf { it.signum() > 0 } ?: return
    val eligible=budgetPlotRows(quotes,result,now)
    val rows = eligible.take(6)
    if (rows.isEmpty()) return
    val scale = maxOf(limit, rows.maxOf { it.first.amount })
    val colors = MaterialTheme.colorScheme
    Card(Modifier.fillMaxWidth().testTag("budget_position_chart")) {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
            Text("网页标价距预算", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold)
            Text("预算 ¥${limit.stripTrailingZeros().toPlainString()} · 蓝线为预算上限",
                style = MaterialTheme.typography.bodySmall)
            rows.forEach { (quote,alternative) ->
                val difference = quote.amount.subtract(limit)
                val delta = difference.abs().stripTrailingZeros().toPlainString()
                val label = alternative.label + (quote.configuration?.let { " · $it" } ?: "")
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
            if(eligible.size>rows.size) Text("图中仅列前 ${rows.size} 条符合显示条件的标价，其余在上方报价清单核对。",style=MaterialTheme.typography.bodySmall)
            Text("仅显示近期人民币网页标价，结算条件按原页核对；预算余量不是优惠。", style = MaterialTheme.typography.bodySmall)
        }
    }
}

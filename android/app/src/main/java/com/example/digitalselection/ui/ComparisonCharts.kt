package com.example.digitalselection.ui

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.PathEffect
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.example.digitalselection.model.*
import java.math.BigDecimal
import java.util.Locale
import kotlin.math.abs
import kotlin.math.ceil
import kotlin.math.floor
import kotlin.math.log10
import kotlin.math.pow

internal data class PlotScale(val start: Double, val end: Double, val ticks: List<Double>) {
    fun proportion(value: Double): Float = ((value - start) / (end - start)).coerceIn(0.0, 1.0).toFloat()
}

internal fun plotScale(minimum: Double, maximum: Double): PlotScale {
    val first = minimum.takeIf { it.isFinite() } ?: 0.0
    val last = maximum.takeIf { it.isFinite() && it > first } ?: first + 1.0
    val span = last - first
    if (first == 0.0 && span < 1e-9) return PlotScale(0.0, 1.0, listOf(0.0, .25, .5, .75, 1.0))
    if (!span.isFinite() || span <= 0) return PlotScale(0.0, 1.0, listOf(0.0, .25, .5, .75, 1.0))
    val rawStep = span / 4.0
    val power = 10.0.pow(floor(log10(rawStep)))
    if (!power.isFinite() || power <= 0) return PlotScale(first, last, listOf(first,last))
    val step = (listOf(1.0, 2.0, 2.5, 5.0, 10.0).firstOrNull { it >= rawStep / power } ?: 10.0) * power
    val low = floor(first / step) * step
    val high = ceil(last / step) * step
    if (!low.isFinite() || !high.isFinite() || high <= low) return PlotScale(first, last, listOf(first,last))
    val steps = ((high - low) / step + .5).toInt().coerceIn(1, 8)
    return PlotScale(low, high, List(steps + 1) { low + step * it })
}

internal fun axisText(number: Double): String =
    if (abs(number) >= 1_000_000 || (number != 0.0 && abs(number) < 0.001)) String.format(Locale.ROOT, "%.2g", number)
    else BigDecimal.valueOf(number).setScale(3, java.math.RoundingMode.HALF_UP).stripTrailingZeros().toPlainString()

@Composable
internal fun seriesPalette(): List<Color> = listOf(
    MaterialTheme.colorScheme.primary, MaterialTheme.colorScheme.tertiary,
    MaterialTheme.colorScheme.secondary
)

@Composable
private fun ChartOption(label: String, current: Boolean, modifier: Modifier = Modifier, select: () -> Unit) {
    FilterChip(selected = current, onClick = select, modifier = modifier, label = { Text(label) })
}

@Composable
internal fun SpecChart(
    block: ResultBlock.Metric, result: AnalysisResult, appliedBudget: String?, onEvidence: (List<EvidenceRef>) -> Unit
) {
    val chartData = remember(block.data) { block.data.mapNotNull { row -> row.value.numeric()?.takeIf { it.isFinite() && it >= 0 }?.let { row to it } } }
    // The evidence rules own comparability. Missing values never become zero-height bars.
    val shared = block.comparable == "comparable" && chartData.size >= 2
    val budget = appliedBudget?.toDoubleOrNull()?.takeIf { it.isFinite() && it >= 0 && block.unit == "CNY" }
    var table by remember(block.id, result.id) { mutableStateOf(false) }
    var picked by remember(block.id, result.id) { mutableIntStateOf(0) }
    var conditions by remember(block.id, result.id) { mutableStateOf(false) }
    val palette = seriesPalette()
    val grid = MaterialTheme.colorScheme.outlineVariant
    Card(Modifier.fillMaxWidth(), shape = RoundedCornerShape(19.dp),
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface)) {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Text(block.title, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold)
            if (shared) Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                ChartOption("图形", !table) { table = false }
                ChartOption("数据表", table) { table = true }
            } else Text("分开显示来源记录", style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.tertiary)
            if (shared && !table) {
                val scale = plotScale(0.0, maxOf(chartData.maxOf { it.second }, budget ?: 0.0))
                val highlighted = chartData[picked.coerceIn(chartData.indices)]
                Text(block.unit, style = MaterialTheme.typography.labelSmall)
                Row(Modifier.fillMaxWidth().height(146.dp)) {
                    YAxis(scale, Modifier.width(45.dp).fillMaxHeight())
                    Canvas(Modifier.weight(1f).fillMaxHeight().testTag("workspace_spec_plot_${block.metricId}")
                        .pointerInput(chartData) {
                            detectTapGestures { p -> picked = (p.x / size.width * chartData.size).toInt().coerceIn(chartData.indices) }
                        }.semantics {
                            contentDescription = "${block.title}，单位 ${block.unit}。也可切换至数据表。"
                        }) {
                        scale.ticks.forEach { value ->
                            val y = size.height * (1f - scale.proportion(value))
                            drawLine(grid, Offset(0f,y), Offset(size.width,y), 1.dp.toPx())
                        }
                        val lane = size.width / chartData.size
                        val width = minOf(lane * .47f, 54.dp.toPx())
                        chartData.forEachIndexed { index, item ->
                            val h = size.height * scale.proportion(item.second)
                            val x = lane * (index + .5f) - width / 2f
                            if (h > 0f) drawRoundRect(palette[index % palette.size].copy(alpha = if (index == picked) .98f else .68f),
                                Offset(x,size.height-h), Size(width,h), CornerRadius(5.dp.toPx()))
                            else drawLine(palette[index % palette.size], Offset(x,size.height-1), Offset(x+width,size.height-1), 2.dp.toPx())
                        }
                        budget?.let { amount ->
                            val y = size.height * (1f - scale.proportion(amount))
                            drawLine(palette[1],Offset(0f,y),Offset(size.width,y),2.dp.toPx(),
                                pathEffect = PathEffect.dashPathEffect(floatArrayOf(8.dp.toPx(),4.dp.toPx())))
                        }
                    }
                }
                Row(Modifier.fillMaxWidth().padding(start = 45.dp)) {
                    chartData.forEachIndexed { index, (row, _) ->
                        Text(result.label(row.alternativeId), Modifier.weight(1f).padding(horizontal = 2.dp),
                            color = palette[index % palette.size], style = MaterialTheme.typography.labelSmall,
                            textAlign = androidx.compose.ui.text.style.TextAlign.Center, maxLines = 1, overflow = TextOverflow.Ellipsis)
                    }
                }
                budget?.let { Text("虚线 · 预算 ${axisText(it)} CNY", style = MaterialTheme.typography.labelSmall) }
                TextButton(onClick = { onEvidence(highlighted.first.basis.refs) }, enabled = highlighted.first.basis.refs.isNotEmpty()) {
                    Text("${result.label(highlighted.first.alternativeId)} · ${highlighted.first.value.display()} · 查看依据")
                }
                if (chartData.size < block.data.size) Text("缺失项可在数据表查看", style = MaterialTheme.typography.labelSmall)
            } else {
                block.data.forEach { row ->
                    HorizontalDivider()
                    Row(Modifier.fillMaxWidth().testTag("metric_${block.metricId}_${row.alternativeId}")
                        .clickable(enabled = row.basis.refs.isNotEmpty()) { onEvidence(row.basis.refs) }
                        .padding(vertical = 9.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        Text(result.label(row.alternativeId), Modifier.weight(1f), style = MaterialTheme.typography.bodyMedium)
                        Text(row.value.display(), style = MaterialTheme.typography.bodyMedium, fontWeight = FontWeight.SemiBold)
                    }
                    (row.value as? Value.Missing)?.let { Text(it.reason, style = MaterialTheme.typography.bodySmall) }
                }
            }
            TextButton(onClick = { conditions = !conditions }) { Text(if (conditions) "收起统计口径" else "统计口径") }
            if (conditions) Text(block.conditions, style = MaterialTheme.typography.bodySmall)
        }
    }
}

@Composable
private fun YAxis(scale: PlotScale, modifier: Modifier) {
    Column(modifier, verticalArrangement = Arrangement.SpaceBetween) {
        scale.ticks.asReversed().forEach { Text(axisText(it), style = MaterialTheme.typography.labelSmall, maxLines = 1) }
    }
}

@Composable
internal fun MeasurementCurve(
    block: ResultBlock.Curve, result: AnalysisResult, onEvidence: (List<EvidenceRef>) -> Unit
) {
    val shared = block.comparable == "comparable"
    val chip = block.metricId.startsWith("soc_efficiency_")
    var enabled by remember(block.id, result.id) {
        mutableStateOf((if (shared) block.series else block.series.take(1)).map { it.alternativeId }.toSet())
    }
    var selected by remember(block.id, result.id, enabled) { mutableStateOf<Double?>(null) }
    var conditions by remember(block.id, result.id) { mutableStateOf(false) }
    val shown = remember(block.series, enabled) { block.series.filter { it.alternativeId in enabled } }
    var table by remember(block.id, result.id) { mutableStateOf(false) }
    var page by remember(shown) { mutableIntStateOf(0) }
    val segments = remember(shown) { shown.associate { it.alternativeId to segmentPoints(it.points) } }
    val powerPresets = if (chip && shown.size > 1 && shown.all { it.points.size >= 4 }) {
        listOf(2.0, 5.0, 8.0).filter { at -> shown.all { at in it.points.first().x..it.points.last().x } }
    } else emptyList()
    val rawPoints = remember(shown) { shown.flatMap { it.points } }
    val sampleXs = remember(rawPoints) { rawPoints.map { it.x }.distinct().sorted() }
    val usable = remember(rawPoints) { rawPoints.filter { it.x.isFinite() && it.y?.isFinite() == true } }
    val xs = remember(sampleXs) { plotScale(sampleXs.firstOrNull() ?: 0.0, sampleXs.lastOrNull() ?: 1.0) }
    val ys = remember(usable) { plotScale(minOf(0.0, usable.minOfOrNull { it.y!! } ?: 0.0), usable.maxOfOrNull { it.y!! } ?: 1.0) }
    val palette = seriesPalette()
    val grid = MaterialTheme.colorScheme.outlineVariant
    val crosshair = MaterialTheme.colorScheme.onSurfaceVariant
    Card(Modifier.fillMaxWidth(), shape = RoundedCornerShape(19.dp),
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface)) {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Text(block.title, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold)
            if (!shared) Text("独立坐标 · 切换商品查看", style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.tertiary)
            if (chip) Text("来源样机主板功耗，不是本机续航；分数限于同一测试子项。来源曲线点不等于逐点实测。",
                style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            Row(Modifier.horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                block.series.forEachIndexed { index, line ->
                    FilterChip(selected = line.alternativeId in enabled, onClick = {
                        enabled = when {
                            !shared -> setOf(line.alternativeId)
                            line.alternativeId in enabled -> enabled - line.alternativeId
                            else -> enabled + line.alternativeId
                        }
                    }, modifier = Modifier.testTag("curve_toggle_${block.id}_${line.alternativeId}"),
                        label = { Text(result.label(line.alternativeId)) },
                        leadingIcon = { Text("●", color = palette[index % palette.size]) })
                }
            }
            if (sampleXs.isNotEmpty()) Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                ChartOption("曲线", !table, Modifier.testTag("curve_view_${block.id}")) { table = false }
                ChartOption("逐点读数", table, Modifier.testTag("curve_table_${block.id}")) { table = true }
            }
            if (table && sampleXs.isNotEmpty()) {
                Text("来源数据点；缺失不填零，表格不插值。", Modifier.testTag("curve_table_note_${block.id}"), style = MaterialTheme.typography.bodySmall)
                for (at in curvePage(sampleXs, page)) {
                    HorizontalDivider()
                    Text("${axisText(at)} ${block.xUnit}", fontWeight = FontWeight.SemiBold)
                    shown.forEach { line ->
                        val value = readCurve(line.points, at, false).first
                        Text(result.label(line.alternativeId) + " · " +
                                (value?.let { axisText(it) + " " + block.yUnit } ?: "无来源读数"),
                            style = MaterialTheme.typography.bodySmall)
                    }
                }
                val last = (sampleXs.size - 1)/6
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    TextButton({ page-- }, enabled = page > 0) { Text("上一页") }
                    Text("${page + 1} / ${last + 1}")
                    TextButton({ page++ }, enabled = page < last) { Text("下一页") }
                }
            } else if (usable.isNotEmpty()) {
                if (powerPresets.isNotEmpty()) Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    powerPresets.forEach { power ->
                        FilterChip(selected = selected == power, onClick = { selected = power },
                            label = { Text("${axisText(power)} W") })
                    }
                }
                Text("${block.yLabel} · ${block.yUnit}", style = MaterialTheme.typography.labelSmall)
                Row(Modifier.fillMaxWidth().height(170.dp)) {
                    YAxis(ys, Modifier.width(45.dp).fillMaxHeight())
                    Canvas(Modifier.weight(1f).fillMaxHeight().testTag("curve_plot_${block.id}")
                        .pointerInput(shown) {
                            detectTapGestures { point ->
                                val target = xs.start + (xs.end - xs.start) * (point.x / size.width).coerceIn(0f,1f)
                                selected = if (chip && shown.any { it.points.size >= 4 }) target
                                    else nearestCurveX(sampleXs, target)
                            }
                        }.semantics { contentDescription = "${block.title}，${block.xUnit} 与 ${block.yUnit}，可切换逐点读数；两点间估读有标记" }) {
                        fun x(v: Double) = size.width * xs.proportion(v)
                        fun y(v: Double) = size.height * (1 - ys.proportion(v))
                        ys.ticks.forEach { drawLine(grid,Offset(0f,y(it)),Offset(size.width,y(it)),1.dp.toPx()) }
                        xs.ticks.forEach { drawLine(grid,Offset(x(it),0f),Offset(x(it),size.height),1.dp.toPx()) }
                        shown.forEach { line ->
                            val color = palette[block.series.indexOf(line) % palette.size]
                            if (chip && line.points.size < 4) {
                                line.points.forEach { point -> point.y?.let { drawCircle(color, 3.6.dp.toPx(), Offset(x(point.x), y(it))) } }
                                return@forEach
                            }
                            segments.getValue(line.alternativeId).forEach { segment ->
                                val path = Path().apply {
                                    segment.forEachIndexed { i, point ->
                                        if (i == 0) moveTo(x(point.x),y(point.y!!)) else lineTo(x(point.x),y(point.y!!))
                                    }
                                }
                                drawPath(path,color,style=Stroke(2.4.dp.toPx(),cap=StrokeCap.Round,join=StrokeJoin.Round))
                                if (segment.size == 1) drawCircle(color,3.dp.toPx(),Offset(x(segment[0].x),y(segment[0].y!!)))
                            }
                        }
                        selected?.let { v ->
                            drawLine(crosshair,Offset(x(v),0f),Offset(x(v),size.height),1.dp.toPx(),
                                pathEffect=PathEffect.dashPathEffect(floatArrayOf(6.dp.toPx(),4.dp.toPx())))
                            shown.forEach { line ->
                                readingAt(line, v, chip).first?.let { value ->
                                    drawCircle(palette[block.series.indexOf(line) % palette.size],4.dp.toPx(),Offset(x(v),y(value)))
                                }
                            }
                        }
                    }
                }
                BoxWithConstraints(Modifier.fillMaxWidth().padding(start = 45.dp).height(18.dp)) {
                    val ticks = if (xs.ticks.size > 5) xs.ticks.filterIndexed { i, _ -> i % 2 == 0 || i == xs.ticks.lastIndex } else xs.ticks
                    val labelWidth = minOf(43.dp, maxWidth / ticks.size)
                    ticks.forEach {
                        Text(axisText(it), Modifier.offset(x = (maxWidth - labelWidth) * xs.proportion(it))
                            .width(labelWidth), style = MaterialTheme.typography.labelSmall,
                            textAlign = androidx.compose.ui.text.style.TextAlign.Center, maxLines = 1)
                    }
                }
                Text("${block.xLabel} · ${block.xUnit}", Modifier.align(Alignment.CenterHorizontally), style = MaterialTheme.typography.labelSmall)
                selected?.let { at ->
                    Column(Modifier.fillMaxWidth().background(MaterialTheme.colorScheme.secondaryContainer,RoundedCornerShape(12.dp)).padding(10.dp)) {
                        Text("${axisText(at)} ${block.xUnit}", fontWeight = FontWeight.SemiBold)
                        shown.forEach { line ->
                            val (v, estimate) = readingAt(line, at, chip)
                            val item = v?.let { axisText(it) + " " + block.yUnit + if (estimate) " · 曲线估读" else "" } ?: "此处无来源读数"
                            Text("${result.label(line.alternativeId)} · $item",
                                style = MaterialTheme.typography.bodySmall)
                        }
                    }
                } ?: Text(if (chip) "点图查看来源曲线；两点间的估读会标注，稀疏数据只画点。" else "点击曲线查看采样值",
                    style = MaterialTheme.typography.labelSmall)
            } else Text(if (shown.isEmpty()) "选择商品查看曲线" else "没有可绘制的采样")
            Row(horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                TextButton(onClick = { onEvidence(shown.flatMap { it.basis.refs }.distinct()) },
                    enabled = shown.any { it.basis.refs.isNotEmpty() }) { Text("来源证据") }
                TextButton(onClick = { conditions = !conditions }) { Text(if (conditions) "收起口径" else "统计口径") }
            }
            if (conditions) Text(block.conditions, style = MaterialTheme.typography.bodySmall)
        }
    }
}

private fun readingAt(series: Series, at: Double, chip: Boolean): Pair<Double?, Boolean> =
    readCurve(series.points, at, chip)

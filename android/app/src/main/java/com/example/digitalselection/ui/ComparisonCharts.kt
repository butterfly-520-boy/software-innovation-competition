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
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.draw.drawWithCache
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
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.stateDescription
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
    fun proportion(value: Double): Float {
        if (!value.isFinite() || end <= start) return 0f
        val span = end-start
        val scale = if (span.isFinite()) (value-start)/span else {
            val bound=maxOf(abs(start),abs(end))
            (value/bound-start/bound)/(end/bound-start/bound)
        }
        return scale.takeIf { it.isFinite() }?.coerceIn(0.0,1.0)?.toFloat() ?: 0f
    }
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
    if (!number.isFinite()) "—"
    else if (abs(number) >= 1_000_000 || (number != 0.0 && abs(number) < 0.001)) String.format(Locale.ROOT, "%.2g", number)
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

@OptIn(ExperimentalLayoutApi::class)
@Composable
internal fun SpecChart(
    block: ResultBlock.Metric, result: AnalysisResult, appliedBudget: String?, onEvidence: (List<EvidenceRef>) -> Unit
) {
    val chartData = remember(block.data) { block.data.mapNotNull { row -> row.value.numeric()?.takeIf { it.isFinite() && it >= 0 }?.let { row to it } } }
    // The evidence rules own comparability. Missing values never become zero-height bars.
    val shared = block.comparable == "comparable" && chartData.size >= 2
    val budget = appliedBudget?.toDoubleOrNull()?.takeIf { it.isFinite() && it >= 0 && block.unit == "CNY" }
    val fontScale = LocalDensity.current.fontScale
    val compact = fontScale >= 1.3f || LocalConfiguration.current.screenWidthDp in 1..340
    var tableOverride by rememberSaveable(block.id, result.id) { mutableStateOf<Boolean?>(null) }
    val table = tableOverride ?: compact
    var picked by remember(block.id, result.id) { mutableIntStateOf(0) }
    var conditions by remember(block.id, result.id) { mutableStateOf(false) }
    val palette = seriesPalette()
    val grid = MaterialTheme.colorScheme.outlineVariant
    Card(Modifier.fillMaxWidth(), shape = RoundedCornerShape(19.dp),
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface)) {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Text(block.title, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold)
            if (shared) FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                ChartOption("图形", !table) { tableOverride = false }
                ChartOption("数据表", table) { tableOverride = true }
            } else Text("分开显示来源记录", style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.tertiary)
            if (shared && !table) {
                val scale = plotScale(0.0, maxOf(chartData.maxOf { it.second }, budget ?: 0.0))
                val highlighted = chartData[picked.coerceIn(chartData.indices)]
                Text(block.unit, style = MaterialTheme.typography.labelSmall)
                val axisWidth = (maxOf(45f,scale.ticks.maxOf { axisText(it).length }*7f+4f)*fontScale).coerceIn(45f,112f).dp
                Row(Modifier.fillMaxWidth().height(maxOf(146f,scale.ticks.size*18f*fontScale).dp)) {
                    YAxis(scale, Modifier.width(axisWidth).fillMaxHeight())
                    Canvas(Modifier.weight(1f).fillMaxHeight().testTag("workspace_spec_plot_${block.metricId}")
                        .pointerInput(chartData) {
                            detectTapGestures { p -> if(size.width>0) picked = (p.x / size.width * chartData.size).toInt().coerceIn(chartData.indices) }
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
                Row(Modifier.fillMaxWidth().padding(start = axisWidth)) {
                    chartData.forEachIndexed { index, (row, _) ->
                        Text(result.label(row.alternativeId), Modifier.weight(1f).padding(horizontal = 2.dp),
                            color = palette[index % palette.size], style = MaterialTheme.typography.labelSmall,
                            textAlign = androidx.compose.ui.text.style.TextAlign.Center, maxLines = 1, overflow = TextOverflow.Ellipsis)
                    }
                }
                budget?.let { Text("虚线 · 预算 ${appliedBudget?.toBigDecimalOrNull()?.stripTrailingZeros()?.toPlainString() ?: sourcePointText(it)} CNY", style = MaterialTheme.typography.labelSmall) }
                TextButton(onClick = { onEvidence(highlighted.first.basis.refs) }, enabled = highlighted.first.basis.refs.isNotEmpty()) {
                    Text("${result.label(highlighted.first.alternativeId)} · ${highlighted.first.value.display()} · 查看依据")
                }
                if (chartData.size < block.data.size) Text("缺失项可在数据表查看", style = MaterialTheme.typography.labelSmall)
            } else {
                block.data.forEach { row ->
                    HorizontalDivider()
                    val modifier=Modifier.fillMaxWidth().testTag("metric_${block.metricId}_${row.alternativeId}")
                        .clickable(enabled=row.basis.refs.isNotEmpty(),onClickLabel="查看该记录依据") { onEvidence(row.basis.refs) }
                        .heightIn(min=48.dp).padding(vertical=9.dp)
                    if (compact) Column(modifier,verticalArrangement=Arrangement.spacedBy(4.dp)) {
                        Text(result.label(row.alternativeId), style=MaterialTheme.typography.bodyMedium)
                        Text(row.value.display(), style=MaterialTheme.typography.bodyMedium,fontWeight=FontWeight.SemiBold)
                    } else Row(modifier,horizontalArrangement=Arrangement.spacedBy(8.dp)) {
                        Text(result.label(row.alternativeId), Modifier.weight(1f), style=MaterialTheme.typography.bodyMedium)
                        Text(row.value.display(), style=MaterialTheme.typography.bodyMedium,fontWeight=FontWeight.SemiBold)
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
    val fontScale=LocalDensity.current.fontScale
    BoxWithConstraints(modifier) {
        val labelHeight=(18f*fontScale).dp
        val maxTop=(maxHeight-labelHeight).coerceAtLeast(0.dp)
        scale.ticks.forEach { tick ->
            // Use the same vertical coordinate as the gridline. Keep the
            // endpoint label inside the viewport rather than allowing it to clip.
            val top=(maxHeight*(1f-scale.proportion(tick))-labelHeight/2).coerceIn(0.dp,maxTop)
            Text(axisText(tick),Modifier.offset(y=top).fillMaxWidth().padding(end=4.dp),
                style=MaterialTheme.typography.labelSmall,textAlign=androidx.compose.ui.text.style.TextAlign.End,
                maxLines=1,softWrap=false)
        }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
internal fun MeasurementCurve(
    block: ResultBlock.Curve, result: AnalysisResult, onEvidence: (List<EvidenceRef>) -> Unit
) {
    // Multiple records may name the same purchasing candidate. Their ordinals
    // and individual citations must not be collapsed into one apparent curve.
    val shared = remember(block.series, block.comparable) { independentSeries(block.series, block.comparable) }
    val chip = block.metricId.startsWith("soc_efficiency_")
    val compact = LocalDensity.current.fontScale >= 1.3f || LocalConfiguration.current.screenWidthDp in 1..340
    var enabled by remember(block.id, result.id, block.series, shared) {
        mutableStateOf((if (shared) block.series.indices.toList() else block.series.indices.take(1)).toSet())
    }
    val ordinals = remember(block.series, enabled) { block.series.indices.filter { it in enabled } }
    val selectedState = remember(block.id, result.id, ordinals) { mutableStateOf<Double?>(null) }
    val selected by selectedState
    var conditions by remember(block.id, result.id) { mutableStateOf(false) }
    var tableOverride by rememberSaveable(block.id, result.id) { mutableStateOf<Boolean?>(null) }
    val table = tableOverride ?: compact
    var page by rememberSaveable(block.id,result.id,ordinals.joinToString(",")) { mutableIntStateOf(0) }
    val shown = remember(block.series, ordinals) { ordinals.map { block.series[it] } }
    val powerPresets = remember(chip, shown) {
        if (chip && shown.size > 1 && shown.all { it.points.size >= 4 }) {
            listOf(2.0, 5.0, 8.0).filter { at -> shown.all { at in it.points.first().x..it.points.last().x } }
        } else emptyList()
    }
    val rawPoints = remember(shown) { shown.flatMap { it.points } }
    val sampleXs = remember(rawPoints) { rawPoints.map { it.x }.filter { it.isFinite() }.distinct().sorted() }
    val usable = remember(rawPoints) { rawPoints.filter { it.x.isFinite() && it.y?.isFinite() == true } }
    val xs = remember(sampleXs) { plotScale(sampleXs.firstOrNull() ?: 0.0, sampleXs.lastOrNull() ?: 1.0) }
    val ys = remember(usable) { plotScale(minOf(0.0, usable.minOfOrNull { it.y!! } ?: 0.0), usable.maxOfOrNull { it.y!! } ?: 1.0) }
    val geometry = remember(block.series,ordinals,xs,ys,chip) { prepareCurveGeometry(block.series,ordinals,xs,ys,chip) }
    val palette = seriesPalette()
    val grid = MaterialTheme.colorScheme.outlineVariant
    val crosshair = MaterialTheme.colorScheme.onSurfaceVariant
    fun lineLabel(index: Int) = curveOrdinalLabel(block.series,index,result.label(block.series[index].alternativeId))
    Card(Modifier.fillMaxWidth(), shape = RoundedCornerShape(19.dp),
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface)) {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Text(block.title, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold)
            if (!shared) Text("独立坐标 · 逐条测试记录查看，不按相同条件混排", style = MaterialTheme.typography.labelMedium,
                color = MaterialTheme.colorScheme.tertiary)
            if (chip) Text("来源样机主板功耗，不是本机续航；分数限于同一测试子项。来源曲线点不等于逐点实测。",
                style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            FlowRow(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                block.series.forEachIndexed { index, line ->
                    val duplicate = block.series.count { it.alternativeId == line.alternativeId } > 1
                    val tag = "curve_toggle_${block.id}_${line.alternativeId}" + if (duplicate) "_$index" else ""
                    FilterChip(selected = index in enabled, onClick = {
                        enabled = when {
                            !shared -> setOf(index)
                            index in enabled -> enabled - index
                            else -> enabled + index
                        }
                    }, modifier = Modifier.testTag(tag),
                        label = { Text(lineLabel(index)) },
                        leadingIcon = { Text("${index+1}", color = palette[index % palette.size]) })
                }
            }
            if (sampleXs.isNotEmpty()) FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                ChartOption("曲线", !table, Modifier.testTag("curve_view_${block.id}")) { tableOverride = false }
                ChartOption("逐点读数", table, Modifier.testTag("curve_table_${block.id}")) { tableOverride = true }
            }
            if (table && sampleXs.isNotEmpty()) {
                Text("来源数据点；缺失不填零，表格不插值。", Modifier.testTag("curve_table_note_${block.id}"), style = MaterialTheme.typography.bodySmall)
                for ((offset,at) in curvePage(sampleXs, page).withIndex()) {
                    HorizontalDivider()
                    Text("${sourcePointText(at)} ${block.xUnit}", fontWeight = FontWeight.SemiBold,
                        modifier = Modifier.semantics { heading() })
                    ordinals.forEach { index ->
                        val line = block.series[index]
                        val value = readCurve(line.points, at, false).first
                        val reading = value?.let { "${sourcePointText(it)} ${block.yUnit}" } ?: "无来源读数"
                        Column(Modifier.fillMaxWidth()) {
                            Text(lineLabel(index)+" · "+reading, style = MaterialTheme.typography.bodyMedium)
                            if (line.basis.refs.isNotEmpty()) TextButton(
                                onClick = { onEvidence(line.basis.refs) },
                                modifier = Modifier.testTag("curve_table_evidence_${block.id}_${page}_${offset}_$index")
                            ) { Text("查看该记录依据 · "+lineLabel(index)) }
                        }
                    }
                }
                val last = (sampleXs.size - 1)/6
                FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    TextButton({ page-- }, enabled = page > 0, modifier = Modifier.testTag("curve_page_prev_${block.id}")) { Text("上一页") }
                    Text("第 ${page + 1} / ${last + 1} 页", Modifier.align(Alignment.CenterVertically))
                    TextButton({ page++ }, enabled = page < last, modifier = Modifier.testTag("curve_page_next_${block.id}")) { Text("下一页") }
                }
            } else if (usable.isNotEmpty()) {
                if (powerPresets.isNotEmpty()) FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    powerPresets.forEach { power ->
                        FilterChip(selected = selected == power, onClick = { selectedState.value = power },
                            label = { Text("${axisText(power)} W") })
                    }
                }
                Text("${block.yLabel} · ${block.yUnit}", style = MaterialTheme.typography.labelSmall)
                val fontScale = LocalDensity.current.fontScale
                val axisWidth = (maxOf(45f,ys.ticks.maxOf { axisText(it).length }*7f+4f)*fontScale).coerceIn(45f,112f).dp
                val plotHeight = maxOf(170f, ys.ticks.size*18f*fontScale).dp
                Row(Modifier.fillMaxWidth().height(plotHeight)) {
                    YAxis(ys, Modifier.width(axisWidth).fillMaxHeight())
                    CurveCachedCanvas(
                        Modifier.weight(1f).fillMaxHeight().testTag("curve_plot_${block.id}"),
                        block, ordinals, geometry, sampleXs, xs, ys, palette, grid, crosshair, chip, selectedState
                    )
                }
                BoxWithConstraints(Modifier.fillMaxWidth().padding(start = axisWidth).heightIn(min = (25*fontScale).dp)) {
                    val ticks = if (compact || xs.ticks.size > 5) listOf(xs.start, xs.end) else xs.ticks
                    val labelWidth=minOf((70f*fontScale).dp,maxWidth/ticks.size)
                    val maxOffset=(maxWidth-labelWidth).coerceAtLeast(0.dp)
                    ticks.forEachIndexed { index,tick ->
                        // Preserve the real x-axis endpoints. Center only the
                        // interior labels at their actual tick positions.
                        val (offset,align)=when(index) {
                            0 -> 0.dp to androidx.compose.ui.text.style.TextAlign.Start
                            ticks.lastIndex -> maxOffset to androidx.compose.ui.text.style.TextAlign.End
                            else -> (maxWidth*xs.proportion(tick)-labelWidth/2).coerceIn(0.dp,maxOffset) to
                                androidx.compose.ui.text.style.TextAlign.Center
                        }
                        val tag=when(index) {
                            0 -> "curve_axis_x_start_${block.id}"
                            ticks.lastIndex -> "curve_axis_x_end_${block.id}"
                            else -> "curve_axis_x_tick_${block.id}_$index"
                        }
                        Text(axisText(tick),Modifier.offset(x=offset).width(labelWidth).testTag(tag),
                            style=MaterialTheme.typography.labelSmall,textAlign=align)
                    }
                }
                Text("${block.xLabel} · ${block.xUnit}", Modifier.align(Alignment.CenterHorizontally), style = MaterialTheme.typography.labelSmall)
                val previous = adjacentCurveX(sampleXs,selected,false)
                val next = adjacentCurveX(sampleXs,selected,true)
                FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    OutlinedButton(onClick = { selectedState.value = previous }, enabled = previous != null,
                        modifier = Modifier.testTag("curve_point_previous_${block.id}")) { Text("上一采样点") }
                    OutlinedButton(onClick = { selectedState.value = next }, enabled = next != null,
                        modifier = Modifier.testTag("curve_point_next_${block.id}")) { Text("下一采样点") }
                }
                selected?.let { at ->
                    Column(Modifier.fillMaxWidth().background(MaterialTheme.colorScheme.secondaryContainer,RoundedCornerShape(12.dp))
                        .padding(10.dp).semantics { liveRegion = LiveRegionMode.Polite }) {
                        val onSource=sampleXs.binarySearch(at)>=0
                        Text("${if(onSource) sourcePointText(at) else axisText(at)} ${block.xUnit}" +
                            if(onSource) "" else " · 估读位置", fontWeight = FontWeight.SemiBold)
                        ordinals.forEach { index ->
                            val line = block.series[index]
                            val (v, estimate) = readingAt(line, at, chip)
                            Text("${lineLabel(index)} · ${curveReadingText(v,estimate,block.yUnit)}",
                                style = MaterialTheme.typography.bodyMedium)
                            if (line.basis.refs.isNotEmpty()) TextButton(onClick = { onEvidence(line.basis.refs) },
                                modifier = Modifier.testTag("curve_point_evidence_${block.id}_$index")) {
                                Text("查看该记录依据 · "+lineLabel(index))
                            }
                        }
                    }
                } ?: Text(if (chip) "点图或使用采样点按钮；两点间的估读会标注，稀疏数据只画点。" else "点击曲线查看采样值",
                    style = MaterialTheme.typography.labelSmall)
            } else Text(if (shown.isEmpty()) "选择商品查看曲线" else "没有可绘制的采样")
            FlowRow(horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                TextButton(onClick = { onEvidence(shown.flatMap { it.basis.refs }.distinct()) },
                    enabled = shown.any { it.basis.refs.isNotEmpty() }) { Text("来源证据") }
                TextButton(onClick = { conditions = !conditions }) { Text(if (conditions) "收起口径" else "统计口径") }
            }
            if (conditions) Text(block.conditions, style = MaterialTheme.typography.bodySmall)
        }
    }
}

private data class DrawnSegment(val path: Path, val dots: List<Offset>)
private data class DrawnCurve(val ordinal: Int, val segments: List<DrawnSegment>, val dotsOnly: Boolean, val color: Color)

@Composable
private fun CurveCachedCanvas(
    modifier: Modifier, block: ResultBlock.Curve, ordinals: List<Int>, geometry: List<PreparedCurve>,
    sampleXs: List<Double>, xs: PlotScale, ys: PlotScale, palette: List<Color>, grid: Color,
    crosshair: Color, chip: Boolean, selected: MutableState<Double?>
) {
    // The modifier and static Path objects survive point selection. Compose
    // observes selected.value only in onDrawBehind, not while building the cache.
    val cached = remember(block.id,block.series,ordinals,geometry,xs,ys,palette,grid,crosshair,chip,sampleXs,selected) {
        Modifier.drawWithCache {
            fun x(v: Double) = size.width * xs.proportion(v)
            fun y(v: Double) = size.height * (1f - ys.proportion(v))
            val horizontal = ys.ticks.map { y(it) }
            val vertical = xs.ticks.map { x(it) }
            val dashed = PathEffect.dashPathEffect(floatArrayOf(6.dp.toPx(),4.dp.toPx()))
            val prepared = geometry.map { line ->
                val segments = line.segments.map { segment ->
                    val dots = segment.map { Offset(it.x*size.width,it.y*size.height) }
                    val path = Path().apply {
                        dots.forEachIndexed { i,p -> if (i==0) moveTo(p.x,p.y) else lineTo(p.x,p.y) }
                    }
                    DrawnSegment(path,dots)
                }
                DrawnCurve(line.ordinal,segments,line.dotsOnly,palette[line.ordinal % palette.size])
            }
            onDrawBehind {
                horizontal.forEach { yy -> drawLine(grid,Offset(0f,yy),Offset(size.width,yy),1.dp.toPx()) }
                vertical.forEach { xx -> drawLine(grid,Offset(xx,0f),Offset(xx,size.height),1.dp.toPx()) }
                prepared.forEach { line ->
                    line.segments.forEach { segment ->
                        if (line.dotsOnly || segment.dots.size==1) segment.dots.forEach { drawCircle(line.color,3.6.dp.toPx(),it) }
                        else drawPath(segment.path,line.color,style=Stroke(2.4.dp.toPx(),cap=StrokeCap.Round,join=StrokeJoin.Round,
                            pathEffect=if (line.ordinal>=palette.size) dashed else null))
                    }
                }
                selected.value?.let { at ->
                    drawLine(crosshair,Offset(x(at),0f),Offset(x(at),size.height),1.dp.toPx(),pathEffect=dashed)
                    ordinals.forEach { index ->
                        readingAt(block.series[index], at, chip).first?.let { value ->
                            drawCircle(palette[index % palette.size],4.dp.toPx(),Offset(x(at),y(value)))
                        }
                    }
                }
            }
        }
    }
    Spacer(modifier.then(cached).pointerInput(ordinals,xs,sampleXs,chip,block.series) {
        detectTapGestures { point ->
            if (size.width <= 0) return@detectTapGestures
            val target = xs.start + (xs.end - xs.start) * (point.x / size.width).coerceIn(0f,1f)
            selected.value = if (chip && ordinals.any { block.series[it].points.size >= 4 }) target
                else nearestCurveX(sampleXs,target)
        }
    }.semantics {
        contentDescription = "${block.title}，${block.xUnit} 与 ${block.yUnit}，可用采样点按钮或切换逐点读数，估读有标记"
        stateDescription = selected.value?.let {
            if (sampleXs.binarySearch(it)>=0) "已选择来源点 ${sourcePointText(it)} ${block.xUnit}"
            else "估读位置 ${axisText(it)} ${block.xUnit}"
        } ?: "尚未选择读数"
    })
}

private fun readingAt(series: Series, at: Double, chip: Boolean): Pair<Double?, Boolean> =
    readCurve(series.points, at, chip)

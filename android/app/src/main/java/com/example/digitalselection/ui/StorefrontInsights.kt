package com.example.digitalselection.ui

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.luminance
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import com.example.digitalselection.data.ShelfCategory
import com.example.digitalselection.model.localTimestamp
import kotlin.math.roundToInt

private data class ShelfSlice(val label: String, val count: Int, val category: String? = null)

@Composable
internal fun StorefrontInsights(categories: List<ShelfCategory>, close: () -> Unit, showCategory: (String) -> Unit) {
    val all = categories.flatMap { it.products }.distinctBy { it.sku }
    if (all.isEmpty()) return
    val seen = HashSet<String>()
    val categoryRows = categories.map {
        ShelfSlice(it.label, it.products.count { p -> seen.add(p.sku) }, it.id)
    }.filter { it.count > 0 }.sortedByDescending { it.count }
    val recognized = all.mapNotNull { it.brand }.groupingBy { it }.eachCount()
    val top = recognized.entries.sortedByDescending { it.value }.take(5).map { ShelfSlice(it.key, it.value) }
    val rest = all.size - top.sumOf { it.count }
    val brandRows = if (rest > 0) top + ShelfSlice("其他或未识别", rest) else top
    val theme = MaterialTheme.colorScheme
    val palette = if (theme.surface.luminance() > .45)
        listOf(Color(0xff176956), Color(0xff96501f), Color(0xff4f608f), Color(0xffa64861), Color(0xff566519), Color(0xff74767d))
    else listOf(Color(0xff6ed5af), Color(0xffffb879), Color(0xffacbfff), Color(0xfff1a5bc), Color(0xffc6d484), Color(0xffbec2ca))
    var byBrand by rememberSaveable { mutableStateOf(false) }
    val rows = if (byBrand) brandRows else categoryRows
    Dialog(onDismissRequest = close, properties = DialogProperties(usePlatformDefaultWidth = false)) {
        Surface(Modifier.fillMaxSize().testTag("catalog_category_chart"), color = theme.background) {
            Column(Modifier.fillMaxSize().safeDrawingPadding().verticalScroll(rememberScrollState()).padding(22.dp),
                verticalArrangement = Arrangement.spacedBy(18.dp)) {
                Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                    Text("货架概览", Modifier.weight(1f), style = MaterialTheme.typography.headlineMedium, fontWeight = FontWeight.Bold)
                    TextButton(onClick = close) { Text("返回货架") }
                }
                Text(categories.mapNotNull { it.collectedAt }.minOrNull()?.let { "京东公开榜单 · ${localTimestamp(it)}" }
                    ?: "京东公开榜单 · 当前已加载商品", style = MaterialTheme.typography.bodySmall, color = theme.onSurfaceVariant)
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    FilterChip(selected = !byBrand, onClick = { byBrand = false }, label = { Text("品类") })
                    FilterChip(selected = byBrand, onClick = { byBrand = true }, label = { Text("品牌") })
                }
                Box(Modifier.fillMaxWidth().height(191.dp).testTag("catalog_treemap"), contentAlignment = Alignment.Center) {
                    Canvas(Modifier.size(172.dp)) {
                        var start = -90f
                        val style = Stroke(width = 17.dp.toPx())
                        rows.forEachIndexed { index, slice ->
                            val sweep = slice.count * 360f / all.size
                            val gap = if (rows.size > 1) minOf(4f, sweep * .25f) else 0f
                            drawArc(palette[index % palette.size], start + gap / 2, sweep - gap, false, style = style)
                            start += sweep
                        }
                    }
                    Column(horizontalAlignment = Alignment.CenterHorizontally) {
                        Text(all.size.toString(), style = MaterialTheme.typography.displaySmall, fontWeight = FontWeight.Bold)
                        Text("已加载商品", style = MaterialTheme.typography.labelMedium, color = theme.onSurfaceVariant)
                    }
                }
                Surface(shape = RoundedCornerShape(17.dp), color = theme.surface) {
                    Column(Modifier.fillMaxWidth().padding(horizontal = 15.dp)) {
                        rows.forEachIndexed { index, row ->
                            if (index > 0) HorizontalDivider(color = theme.outlineVariant)
                            val tap = row.category?.let { category -> Modifier.clickable(onClickLabel = "查看${row.label}商品") { showCategory(category) } } ?: Modifier
                            Row(Modifier.fillMaxWidth().then(tap).heightIn(min = 51.dp), verticalAlignment = Alignment.CenterVertically,
                                horizontalArrangement = Arrangement.spacedBy(11.dp)) {
                                Box(Modifier.size(10.dp).background(palette[index % palette.size], CircleShape))
                                Text(row.label, Modifier.weight(1f), style = MaterialTheme.typography.bodyMedium)
                                Text("${row.count} 件", fontWeight = FontWeight.Bold, style = MaterialTheme.typography.labelLarge)
                                Text("${(row.count * 100f / all.size).roundToInt()}%", color = theme.onSurfaceVariant,
                                    style = MaterialTheme.typography.labelMedium)
                                if (row.category != null) Text("›", color = theme.primary)
                            }
                        }
                    }
                }
            }
        }
    }
}

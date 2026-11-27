package com.example.digitalselection.ui

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.example.digitalselection.data.ShelfCategory
import com.example.digitalselection.model.localTimestamp
import com.example.digitalselection.ui.theme.WorkspaceLead

private data class StoreCount(val label: String, val count: Int, val categoryId: String? = null)

@OptIn(ExperimentalMaterial3Api::class)
@Composable
internal fun StorefrontInsights(categories: List<ShelfCategory>, close: () -> Unit, showCategory: (String) -> Unit) {
    val products = categories.flatMap { it.products }.distinctBy { it.sku }
    val visited = HashSet<String>()
    val grouped = categories.map { StoreCount(it.label, it.products.count { p -> visited.add(p.sku) }, it.id) }
        .filter { it.count > 0 }
    val recognized = products.filter { it.brand != null }
    val knownBrands = recognized.groupingBy { it.brand.orEmpty() }.eachCount().entries
        .sortedWith(compareByDescending<Map.Entry<String, Int>> { it.value }.thenBy { it.key })
    val brands = knownBrands.take(6).map { StoreCount(it.key, it.value) }.let { shown ->
        val remaining = products.size - shown.sumOf { it.count }
        if (remaining > 0) shown + StoreCount("其他／未识别", remaining) else shown
    }
    var byBrand by rememberSaveable { mutableStateOf(false) }
    val rows = if (byBrand) brands else grouped
    val max = rows.maxOfOrNull { it.count }?.coerceAtLeast(1) ?: 1
    val scheme = MaterialTheme.colorScheme
    ModalBottomSheet(onDismissRequest = close, containerColor = scheme.surface, modifier = Modifier.testTag("catalog_category_chart")) {
        Column(Modifier.verticalScroll(rememberScrollState()).padding(start = 22.dp, end = 22.dp, bottom = 24.dp),
            verticalArrangement = Arrangement.spacedBy(11.dp)) {
            WorkspaceLead("货架概览", categories.mapNotNull { it.collectedAt }.minOrNull()
                ?.let { "榜单采集  ${localTimestamp(it)}" }.orEmpty(), side = products.size.toString())
            Row(horizontalArrangement = Arrangement.spacedBy(7.dp)) {
                FilterChip(selected = !byBrand, onClick = { byBrand = false }, label = { Text("品类") })
                FilterChip(selected = byBrand, onClick = { byBrand = true }, label = { Text("品牌") })
            }
            if (byBrand) Text("根据商品标题归类", style = MaterialTheme.typography.labelSmall, color = scheme.onSurfaceVariant)
            StoreTreemap(rows, showCategory)
            rows.forEach { row ->
                val body: @Composable () -> Unit = {
                    Column(Modifier.padding(horizontal = 12.dp, vertical = 9.dp).semantics {
                        contentDescription = "${row.label}，${row.count} 件"
                    }, verticalArrangement = Arrangement.spacedBy(5.dp)) {
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Text(row.label, Modifier.weight(1f), style = MaterialTheme.typography.labelLarge)
                            Text("${row.count} 件", style = MaterialTheme.typography.labelMedium, fontWeight = FontWeight.Bold)
                        }
                        Box(Modifier.fillMaxWidth().height(7.dp).clip(RoundedCornerShape(50))
                            .background(scheme.surfaceContainerHigh)) {
                            Box(Modifier.fillMaxWidth(row.count.toFloat() / max).fillMaxHeight().clip(RoundedCornerShape(50))
                                .background(Brush.horizontalGradient(listOf(scheme.primary, scheme.secondary))))
                        }
                    }
                }
                if (row.categoryId != null) Surface(onClick = { showCategory(row.categoryId) }, shape = RoundedCornerShape(12.dp),
                    color = scheme.surface, border = BorderStroke(1.dp, scheme.outlineVariant), content = body)
                else Surface(shape = RoundedCornerShape(12.dp), color = scheme.surfaceContainerLow, content = body)
            }
            if (!byBrand) Text("点击品类筛选商品 · 数量仅统计当前京东榜单", style = MaterialTheme.typography.labelSmall)
        }
    }
}

@Composable
private fun StoreTreemap(rows: List<StoreCount>, showCategory: (String) -> Unit) {
    if (rows.isEmpty()) return
    val scheme = MaterialTheme.colorScheme
    val colors = listOf(scheme.primaryContainer, scheme.secondaryContainer, scheme.tertiaryContainer, scheme.surfaceContainerHigh)
    val sorted = rows.sortedByDescending { it.count }
    val total = sorted.sumOf { it.count }
    val middle = sorted.indices.toList().dropLast(1).minByOrNull { index ->
        kotlin.math.abs(total / 2f - sorted.take(index + 1).sumOf { it.count })
    }?.plus(1) ?: sorted.size
    val strips = listOf(sorted.take(middle), sorted.drop(middle)).filter { it.isNotEmpty() }
    Column(Modifier.fillMaxWidth().height(188.dp).testTag("catalog_treemap"),
        verticalArrangement = Arrangement.spacedBy(4.dp)) {
        var track = 0
        strips.forEach { strip ->
            Row(Modifier.fillMaxWidth().weight(strip.sumOf { it.count }.toFloat()),
                horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                strip.forEach { entry ->
                    val tint = colors[track++ % colors.size]
                    val tile = Modifier.weight(entry.count.toFloat()).fillMaxHeight().semantics {
                        contentDescription = "${entry.label}，${entry.count} 件"
                    }
                    val body: @Composable () -> Unit = {
                        Column(Modifier.padding(7.dp), verticalArrangement = Arrangement.Center) {
                            Text(entry.label, color = scheme.onSurface, style = MaterialTheme.typography.labelSmall,
                                maxLines = 1, overflow = androidx.compose.ui.text.style.TextOverflow.Ellipsis)
                            Text(entry.count.toString(), color = scheme.onSurface, style = MaterialTheme.typography.titleMedium,
                                fontWeight = FontWeight.Bold)
                        }
                    }
                    if (entry.categoryId != null) Surface(onClick = { showCategory(entry.categoryId) }, modifier = tile,
                        color = tint, shape = RoundedCornerShape(11.dp), content = body)
                    else Surface(modifier = tile, color = tint, shape = RoundedCornerShape(11.dp), content = body)
                }
            }
        }
    }
}

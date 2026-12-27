package com.example.digitalselection.ui

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.selection.selectableGroup
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import com.example.digitalselection.data.ShelfCategory
import com.example.digitalselection.data.ShelfProduct
import com.example.digitalselection.model.localTimestamp
import kotlin.math.sqrt

internal data class ShelfBrandColumn(val id: String, val label: String)

internal data class ShelfBrandRow(val category: ShelfCategory, val groups: Map<String, List<ShelfProduct>>)

internal fun shelfBrandMatrix(categories: List<ShelfCategory>): Pair<List<ShelfBrandColumn>, List<ShelfBrandRow>> {
    fun ShelfProduct.brandLabel() = brand?.trim()?.takeIf(String::isNotEmpty)
    val products = categories.flatMap { it.products }
    val known = products.filter { it.brandLabel() != null }.distinctBy { it.sku }
        .groupingBy { it.brandLabel().orEmpty() }.eachCount()
    val top = known.entries.sortedWith(compareByDescending<Map.Entry<String, Int>> { it.value }.thenBy { it.key })
        .take(4).map { it.key }.toSet()
    fun group(product: ShelfProduct): String = when (val brand = product.brandLabel()) {
        null -> "unknown"
        in top -> "brand:$brand"
        else -> "other"
    }
    val columns = buildList {
        top.forEach { add(ShelfBrandColumn("brand:$it", it)) }
        if (known.size > top.size) add(ShelfBrandColumn("other", "其他品牌"))
        if (products.any { it.brandLabel() == null }) add(ShelfBrandColumn("unknown", "未标注"))
    }
    val rows = categories.filter { it.products.isNotEmpty() }.map { category ->
        ShelfBrandRow(category, category.products.distinctBy { it.sku }.groupBy(::group))
    }
    return columns to rows
}

@Composable
internal fun StorefrontInsights(
    categories: List<ShelfCategory>,
    activeCategory: String,
    busy: Boolean,
    close: () -> Unit,
    showCategory: (String) -> Unit,
    openProduct: (ShelfProduct) -> Unit,
) {
    val (columns, rows) = remember(categories) { shelfBrandMatrix(categories) }
    if (rows.isEmpty()) return
    val total = remember(categories) { categories.flatMap { it.products }.distinctBy { it.sku }.size }
    var selectedCategory by rememberSaveable { mutableStateOf(activeCategory) }
    var selectedColumn by rememberSaveable { mutableStateOf("") }
    val row = rows.firstOrNull { it.category.id == selectedCategory } ?: rows.first()
    val column = columns.firstOrNull { it.id == selectedColumn && it.id in row.groups }
        ?: columns.first { it.id in row.groups }
    val products = row.groups.getValue(column.id)
    val maximum = remember(rows) { rows.maxOf { r -> r.groups.values.maxOf { it.size } } }
    var expanded by rememberSaveable(row.category.id, column.id) { mutableStateOf(false) }
    val theme = MaterialTheme.colorScheme

    Dialog(onDismissRequest = close, properties = DialogProperties(usePlatformDefaultWidth = false)) {
        Surface(Modifier.fillMaxSize().testTag("catalog_category_chart"), color = theme.background) {
            LazyColumn(
                modifier = Modifier.safeDrawingPadding(),
                contentPadding = PaddingValues(16.dp),
                verticalArrangement = Arrangement.spacedBy(10.dp),
            ) {
                item {
                    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                        Text("货架概览", Modifier.weight(1f), style = MaterialTheme.typography.headlineMedium,
                            fontWeight = FontWeight.Bold)
                        TextButton(onClick = close) { Text("返回货架") }
                    }
                    Text("京东公开榜单 · 已加载 $total 件", style = MaterialTheme.typography.bodySmall,
                        color = theme.onSurfaceVariant)
                }
                item {
                    Surface(shape = RoundedCornerShape(22.dp), color = theme.surface) {
                        Column(Modifier.padding(horizontal = 10.dp, vertical = 12.dp)) {
                            Text("各品类的品牌分布", Modifier.padding(start = 6.dp), style = MaterialTheme.typography.titleMedium,
                                fontWeight = FontWeight.Bold)
                            Text("圆面积代表商品件数", Modifier.padding(start = 6.dp, top = 4.dp, bottom = 9.dp),
                                style = MaterialTheme.typography.labelMedium, color = theme.onSurfaceVariant)
                            Row(Modifier.fillMaxWidth().heightIn(min = 38.dp), verticalAlignment = Alignment.CenterVertically) {
                                Spacer(Modifier.width(49.dp))
                                columns.forEach { brand ->
                                    Text(brand.label, Modifier.weight(1f).padding(horizontal = 1.dp), maxLines = 2,
                                        textAlign = TextAlign.Center, overflow = TextOverflow.Ellipsis,
                                        style = MaterialTheme.typography.labelSmall, color = theme.onSurfaceVariant)
                                }
                            }
                            Column(Modifier.selectableGroup().testTag("catalog_brand_matrix")) {
                                rows.forEach { group ->
                                    Row(verticalAlignment = Alignment.CenterVertically) {
                                        Text(group.category.label, Modifier.width(49.dp).padding(start = 5.dp),
                                            style = MaterialTheme.typography.labelMedium, maxLines = 2, overflow = TextOverflow.Ellipsis)
                                        columns.forEach { brand ->
                                            val count = group.groups[brand.id]?.size ?: 0
                                            val selected = group.category.id == row.category.id && brand.id == column.id
                                            ShelfBrandBubble(count, maximum, selected, brand.id == "unknown",
                                                "${group.category.label} · ${brand.label} · $count 件", Modifier.weight(1f)) {
                                                selectedCategory = group.category.id
                                                selectedColumn = brand.id
                                            }
                                        }
                                    }
                                }
                            }
                        }
                    }
                }
                item {
                    Column(Modifier.fillMaxWidth().padding(horizontal = 5.dp, vertical = 2.dp)) {
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Text("${row.category.label} · ${column.label}", Modifier.weight(1f),
                                style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold)
                            TextButton(onClick = { showCategory(row.category.id) }) { Text("查看整个品类") }
                        }
                        Text("${products.size} 件 / 该品类已加载 ${row.groups.values.sumOf { it.size }} 件",
                            style = MaterialTheme.typography.bodySmall, color = theme.onSurfaceVariant)
                    }
                }
                items(if (expanded) products else products.take(3), key = { it.sku }) { item ->
                    ShelfPreview(item, enabled = !busy) { openProduct(item) }
                }
                if (!expanded && products.size > 3) {
                    item {
                        TextButton(onClick = { expanded = true }, modifier = Modifier.fillMaxWidth()) {
                            Text("展开全部 ${products.size} 件")
                        }
                    }
                }
                item {
                    val collected = categories.mapNotNull { it.collectedAt }.minOrNull()
                    Text(collected?.let { "最早采集 ${localTimestamp(it)} · 各品类按商品编号去重" } ?: "各品类按商品编号去重",
                        Modifier.padding(horizontal = 5.dp), color = theme.onSurfaceVariant, style = MaterialTheme.typography.labelSmall)
                }
            }
        }
    }
}

@Composable
private fun ShelfBrandBubble(
    count: Int, maximum: Int, selected: Boolean, unknown: Boolean, description: String, modifier: Modifier, select: () -> Unit,
) {
    val theme = MaterialTheme.colorScheme
    val shade = when {
        unknown -> theme.surfaceVariant
        selected -> theme.primaryContainer
        else -> theme.secondaryContainer
    }
    Box(modifier.height(48.dp).clip(RoundedCornerShape(10.dp))
        .selectable(selected, enabled = count > 0, role = Role.RadioButton, onClick = select)
        .semantics { contentDescription = description },
        contentAlignment = Alignment.Center,
    ) {
        if (count == 0) {
            Text("–", style = MaterialTheme.typography.labelSmall, color = theme.outline)
        } else {
            Canvas(Modifier.fillMaxSize()) {
                // Area, rather than radius, is proportional to the SKU count.
                val radius = minOf(size.minDimension * .44f, 19.dp.toPx()) * sqrt(count.toFloat() / maximum)
                drawCircle(shade, radius)
                if (selected) drawCircle(theme.primary, radius, style = Stroke(1.6.dp.toPx()))
            }
            Text(count.toString(), style = MaterialTheme.typography.labelSmall, fontWeight = FontWeight.SemiBold,
                color = theme.onSurface)
        }
    }
}

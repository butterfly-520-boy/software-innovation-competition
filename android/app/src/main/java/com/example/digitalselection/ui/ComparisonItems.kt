package com.example.digitalselection.ui

import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp

// Match repository.COMPARISON_LIMIT and the repository's INPUT_LIMIT validation.
private const val COMPARISON_LIMIT = 6
private const val INPUT_LIMIT = 20

@Composable
internal fun ComparisonItems(state: AnalysisState, controller: AnalysisCoordinator, openShelf: () -> Unit) {
    val products = state.result?.alternatives.orEmpty()
    val inputs = state.task?.comparisonInputs.orEmpty()
    val enabled = !state.busy && !state.screenshotBusy
    var showInputs by rememberSaveable { mutableStateOf(false) }
    Card(colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface),
        modifier = Modifier.fillMaxWidth().testTag("manage_comparison_items")) {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(7.dp)) {
            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                Text("对比商品 · ${products.size}/$COMPARISON_LIMIT", Modifier.weight(1f),
                    style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold)
                TextButton(onClick = openShelf) { Text("去货架添加") }
            }
            if (products.isEmpty()) Text(if (state.busy) "正在识别商品…" else "还没有对比商品。")
            products.forEach { product ->
                Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                    Text(product.label, Modifier.weight(1f), maxLines = 2, overflow = TextOverflow.Ellipsis)
                    TextButton(onClick = { controller.removeComparison(alternativeId = product.id) }, enabled = enabled,
                        modifier = Modifier.testTag("remove_comparison_${product.id}")) { Text("移除") }
                }
            }
            if (inputs.isNotEmpty()) {
                HorizontalDivider()
                TextButton(onClick = { showInputs = !showInputs }) {
                    Text(if (showInputs) "收起已导入资料" else "管理已导入资料 · ${inputs.size}/$INPUT_LIMIT")
                }
                if (showInputs) inputs.forEach { input ->
                    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                        Text(input.label, Modifier.weight(1f), maxLines = 2, overflow = TextOverflow.Ellipsis,
                            style = MaterialTheme.typography.bodySmall)
                        TextButton(onClick = { controller.removeComparison(inputIndex = input.index) }, enabled = enabled,
                            modifier = Modifier.testTag("remove_comparison_input_${input.index}")) { Text("移除资料") }
                    }
                }
            }
            if (state.busy) LinearProgressIndicator(Modifier.fillMaxWidth())
            state.error?.let { Text(it, color = MaterialTheme.colorScheme.error) }
        }
    }
}

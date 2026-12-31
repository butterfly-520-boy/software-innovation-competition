package com.example.digitalselection.ui

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.example.digitalselection.model.*

@Composable
internal fun AnalysisSection(title: String, content: @Composable ColumnScope.() -> Unit) {
    Card(Modifier.fillMaxWidth(), shape = MaterialTheme.shapes.large,
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface),
        border = BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant)) {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            Text(title, modifier=Modifier.semantics { heading() }, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold)
            content()
        }
    }
}

@Composable
internal fun AnalysisSourceCard(source: SourceDocument, darkTheme: Boolean, onReview: (String)->Unit = {}) {
    val context = LocalContext.current
    AnalysisSection(source.title ?: "${source.platform ?: "分享"}来源") {
        if (source.origin == "official_discovery") Text("自动补充的官方资料", style = MaterialTheme.typography.labelMedium)
        if (source.origin == "media_discovery") Text("自动补充的媒体测评", style = MaterialTheme.typography.labelMedium)
        Text(sourceStatusLabel(source.status), fontWeight = FontWeight.SemiBold,
            color = if (source.status == "parsed") MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.tertiary,
            modifier = Modifier.testTag("source_status_${source.status}"))
        source.sku?.let { Text(if (source.status in listOf("parsed", "metadata_only")) "商品 SKU：$it" else "链接中的商品编号（待核实）：$it", modifier = Modifier.testTag("source_sku_$it")) }
        Text(source.message, style = MaterialTheme.typography.bodyMedium)
        source.assetId?.let { aid -> TextButton(onClick={onReview(aid)},modifier=Modifier.testTag("review_screenshot_$aid")) { Text("核对截图 / 修改识别结果") } }
        if (source.status == "metadata_only") Text("已取得的标题和身份信息不等于完整测评或实际成交价。", style = MaterialTheme.typography.bodySmall)
        source.collectedAt?.let { Text("资料取得时间：$it", style = MaterialTheme.typography.bodySmall) }
            ?: Text("来源采集时间尚未核验", style = MaterialTheme.typography.bodySmall)
        source.url?.let { url ->
            Text(url, maxLines = 2, style = MaterialTheme.typography.bodySmall)
            TextButton(onClick = { showShoppingSource(context, url, darkTheme) }) { Text("查看原始页面") }
        }
    }
}

private fun sourceStatusLabel(status: String) = when (status) {
    "parsed" -> "已取得可回溯字段"
    "metadata_only" -> "已取得商品信息，指标仍待补充"
    "requires_authorization" -> "来源需要登录或授权"
    "requires_verification" -> "来源需要人工验证"
    "unsupported_source" -> "此来源暂未接入"
    "missing_data" -> "页面缺少可读取信息"
    "awaiting_extraction" -> "材料已保存，等待提取"
    "invalid_url" -> "链接格式不可用"
    else -> "来源暂时不可用"
}

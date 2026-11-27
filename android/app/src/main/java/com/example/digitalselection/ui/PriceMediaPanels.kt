package com.example.digitalselection.ui

import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.example.digitalselection.model.*
import java.time.Instant
import kotlinx.coroutines.delay

@Composable
private fun DataPanel(title: String, tag: String, content: @Composable ColumnScope.() -> Unit) {
    Card(Modifier.fillMaxWidth().testTag(tag), shape = MaterialTheme.shapes.large,
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface)) {
        Column(Modifier.padding(18.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
            Text(title, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold)
            content()
        }
    }
}

@Composable
fun PricePanel(state: AnalysisState, onReload: () -> Unit, onEvidence: (List<EvidenceRef>) -> Unit, onScreenshot: (String)->Unit = {}, darkTheme: Boolean = false) {
    var clock by remember { mutableStateOf(Instant.now()) }
    LaunchedEffect(state.prices) { while (true) { clock = Instant.now(); delay(30_000) } }
    val result = state.result ?: return
    val context = LocalContext.current
    DataPanel("价格与购买条件", "prices_panel") {
        Text("报价按来源和原币种展示。截图价格的拍摄时间、优惠和结算条件需要核对。", style = MaterialTheme.typography.bodySmall)
        if (state.pricesLoading) LinearProgressIndicator(Modifier.fillMaxWidth().testTag("prices_loading"))
        state.pricesError?.let { Text(it, color = MaterialTheme.colorScheme.error, modifier = Modifier.testTag("prices_error")) }
        if (!state.resultIsCurrent) Text("正在更新商品资料，报价将在本次读取完成后展示。", style = MaterialTheme.typography.bodySmall)
        else if (!state.pricesLoading && state.pricesError == null && state.prices?.quotes.isNullOrEmpty())
            Text("当前来源没有可核验标价。可补充商城链接，或刷新商品资料重试。", modifier = Modifier.testTag("prices_empty"))
        TextButton(onClick = onReload, enabled = state.resultIsCurrent && !state.pricesLoading, modifier = Modifier.testTag("reload_reports")) { Text("重新检查报价状态") }
    }
    if (!state.resultIsCurrent) return
    state.prices?.quotes?.let { BudgetPositionChart(it, state.resultBudget, result, clock, onEvidence) }
    state.prices?.quotes?.forEach { quote ->
        var details by rememberSaveable(quote.key) { mutableStateOf(false) }
        val label = result.alternatives.firstOrNull { it.productId == quote.productId }?.label ?: quote.sku ?: "来源报价"
        DataPanel(label, "price_quote_${quote.key}") {
            Text("${quote.currency} ${quote.amount.toPlainString()}", style = MaterialTheme.typography.headlineMedium,
                fontWeight = FontWeight.Bold, modifier = Modifier.testTag("price_amount_${quote.key}"))
            Text(quote.statusText(clock), color = if (quote.isStale(clock) || quote.selection != "single_offer") MaterialTheme.colorScheme.tertiary else MaterialTheme.colorScheme.primary,
                modifier = Modifier.testTag("price_status_${quote.key}"))
            Text("${quote.seller ?: "销售方未披露"} · ${if (quote.market == "US") "美国市场" else quote.market ?: "市场未核实"}", style = MaterialTheme.typography.bodyMedium)
            Text("${if(quote.quoteKind=="screenshot_claim") "上传于" else "采集于"} ${localTimestamp(quote.collectedAt)}", style = MaterialTheme.typography.labelMedium)
            if(quote.assetId!=null) TextButton(onClick={onScreenshot(quote.assetId)},modifier=Modifier.testTag("edit_screenshot_${quote.assetId}")) { Text("查看截图与核对记录 / 纠错") }
            TextButton(onClick = { details = !details }, modifier = Modifier.testTag("price_conditions_${quote.key}")) { Text(if (details) "收起报价条件" else "展开报价条件") }
            if (details) {
                Text("页面SKU：${quote.sku ?: "未披露"}", style = MaterialTheme.typography.bodySmall)
                Text("有效期：${quote.validUntil ?: "未披露"}；库存：${quote.availability ?: "未披露"}", style = MaterialTheme.typography.bodySmall)
                Text("税费、运费、会员价、优惠券和地区补贴未核实，不能据此判断到手价或最低价。", style = MaterialTheme.typography.bodySmall)
            }
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                if (quote.refs.isNotEmpty()) OutlinedButton(onClick = { onEvidence(quote.refs) }, modifier = Modifier.testTag("price_evidence_${quote.key}")) { Text("价格依据") }
                quote.sourceUrl?.let { url -> TextButton(onClick = { showShoppingSource(context, url, darkTheme) }) { Text("商家原页") } }
            }
        }
    }
}

@Composable
internal fun ReviewPanel(state: AnalysisState, onReload: () -> Unit, onEvidence: (List<EvidenceRef>) -> Unit, onPlay: (ReviewClip, List<ReviewClip>) -> Unit) {
    val result = state.result ?: return
    var videos by rememberSaveable(result.id) { mutableStateOf(false) }
    DataPanel("测评资料", "review_navigation") {
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            FilterChip(selected = !videos, onClick = { videos = false }, label = { Text("测试数据") }, modifier = Modifier.testTag("review_data_view"))
            FilterChip(selected = videos, onClick = { videos = true }, label = { Text("视频资料") }, modifier = Modifier.testTag("review_videos_view"))
        }
    }
    if (videos) { VideoPanel(state, onReload, onPlay); return }
    var anc by rememberSaveable(result.id) { mutableStateOf("all") }
    var target by rememberSaveable(result.id) { mutableStateOf("") }
    val measurements = state.reviews?.measurements.orEmpty()
    DataPanel("媒体实测", "reviews_panel") {
        Text("保留媒体、系统版本和测试口径；图形独立展示每条记录。充电输入能量曲线可在指标栏目查看。", style = MaterialTheme.typography.bodySmall)
        if (state.reviewsLoading) LinearProgressIndicator(Modifier.fillMaxWidth().testTag("reviews_loading"))
        state.reviewsError?.let { Text(it, color = MaterialTheme.colorScheme.error, modifier = Modifier.testTag("reviews_error")) }
        if (!state.resultIsCurrent) Text("正在更新商品资料，实测记录将在完成后展示。", style = MaterialTheme.typography.bodySmall)
        else if (!state.reviewsLoading && state.reviewsError == null && measurements.isEmpty())
            Text("当前尚无匹配的实测记录。已接入SoundGuys耳机及极客湾部分整机测试，也可补充测评链接。", modifier = Modifier.testTag("reviews_empty"))
        if (state.reviewsError != null) TextButton(onClick = onReload) { Text("重试读取测评") }
        if (measurements.isNotEmpty()) {
            if (measurements.any { it.evidence.conditionValues["anc"] != null }) Row(Modifier.horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                listOf("all" to "全部状态", "on" to "降噪开启", "off" to "降噪关闭").forEach { (id,label) ->
                    FilterChip(selected = anc == id, onClick = { anc = id }, label = { Text(label) }, modifier = Modifier.testTag("review_filter_$id"))
                }
            }
            Row(Modifier.horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                FilterChip(selected = target.isEmpty(), onClick = { target = "" }, label = { Text("全部商品") }, modifier = Modifier.testTag("review_product_all"))
                result.alternatives.forEach { alt -> FilterChip(selected = target == alt.productId, onClick = { target = alt.productId; anc = "all" },
                    label = { Text(alt.label) }, modifier = Modifier.testTag("review_product_${alt.productId}")) }
            }
        }
    }
    if (!state.resultIsCurrent) return
    val filtered = measurements.filter { (anc == "all" || it.evidence.conditionValues["anc"] == anc) && (target.isEmpty() || target in it.targets) }
    if (measurements.isNotEmpty() && filtered.isEmpty()) DataPanel("筛选结果", "reviews_filtered_empty") { Text("该商品在这个条件下没有实测记录。") }
    filtered.forEach { record ->
        val evidence = record.evidence
        val label = result.alternatives.filter { it.productId in record.targets }.joinToString(" / ") { it.label }
        val cs = evidence.conditionValues
        DataPanel(label.ifBlank { evidence.sourceTitle }, "review_record_${evidence.id}") {
            val metricLabel = when (evidence.metric) {
                "battery_runtime_socpk_5" -> "整机续航 · 5.0"
                "charging_duration_full" -> "来源标注充满时长"
                else -> if (cs["anc"] == "on") "降噪开启" else if (cs["anc"] == "off") "降噪关闭" else "测试条件见原文"
            }
            Text("${cs["publisher"] ?: "测评媒体"} · $metricLabel",
                style = MaterialTheme.typography.labelLarge, color = MaterialTheme.colorScheme.primary)
            Text(measuredDuration(evidence.value), style = MaterialTheme.typography.headlineMedium, fontWeight = FontWeight.Bold,
                modifier = Modifier.testTag("review_value_${evidence.id}"))
            if (cs["sample_status"] == "pre-production sample") Text("工程样机", color = MaterialTheme.colorScheme.tertiary,
                style = MaterialTheme.typography.labelSmall)
            OutlinedButton(onClick = { onEvidence(listOf(EvidenceRef(evidence.id,evidence.version))) }, modifier = Modifier.testTag("review_evidence_${evidence.id}")) { Text("核查测试与原文") }
        }
    }
}

@Composable
private fun VideoPanel(state: AnalysisState, onReload: () -> Unit, onPlay: (ReviewClip, List<ReviewClip>) -> Unit) {
    if (state.videosLoading) LinearProgressIndicator(Modifier.fillMaxWidth())
    state.videosError?.let {
        Text(it, color = MaterialTheme.colorScheme.error)
        TextButton(onClick = onReload) { Text("重试视频资料") }
    }
    if (!state.resultIsCurrent) return
    val clips = state.videos?.videos.orEmpty().distinctBy { it.bvid }
        .sortedBy { it.durationSeconds.takeIf { seconds -> seconds > 0 } ?: Int.MAX_VALUE }
        .map { video ->
        ReviewClip(video.bvid, video.title, video.uploader, video.durationSeconds,
            video.coverUrl ?: FeaturedReviews.firstOrNull { it.bvid == video.bvid }?.cover, video.partCount,
            video.parts.map { PlaybackSegment(it.page, it.cid, it.durationSeconds) },
            video.uploaderId == "367877" && video.identityBasis == "matched_account_id", video.publishedAt)
    }
    if (clips.isNotEmpty()) ReviewGrid(clips) { onPlay(it, clips) }
    else if (!state.videosLoading && state.videosError == null) {
        Text("暂无关联测评视频", modifier = Modifier.testTag("videos_empty"))
    }
}

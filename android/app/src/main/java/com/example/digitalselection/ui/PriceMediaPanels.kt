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
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.example.digitalselection.model.*
import com.example.digitalselection.shopping.canCheckJdPhone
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
private fun priceClock(state: AnalysisState): Instant {
    var now by remember(state.prices, state.observedJdPrices) { mutableStateOf(Instant.now()) }
    LaunchedEffect(state.prices, state.observedJdPrices) { while (true) { delay(5_000); now = Instant.now() } }
    return now
}

internal fun reportMatchesResult(result: AnalysisResult,taskId:String,runId:String,revision:Int):Boolean =
    result.taskId==taskId && result.runId==runId && result.revision==revision

internal fun currentPricesFor(state:AnalysisState):PriceReport? {
    val result=state.result ?: return null
    return state.prices?.takeIf {
        state.resultIsCurrent && reportMatchesResult(result,it.taskId,it.runId,it.revision)
    }
}

@Composable
internal fun CandidatePriceStrip(state: AnalysisState, onOpenPrice: () -> Unit) {
    val alternatives = state.result?.alternatives.orEmpty()
    if (alternatives.isEmpty() || !state.resultIsCurrent) return
    val visiblePrices=currentPricesFor(state)
    val current=remember(state,visiblePrices) {
        state.copy(prices=visiblePrices?.copy(quotes=visiblePrices.quotes.filter { quote ->
            quote.refs.isNotEmpty() && state.result?.declaredEvidence?.containsAll(quote.refs)==true
        }))
    }
    val compact=LocalDensity.current.fontScale>=1.3f || LocalConfiguration.current.screenWidthDp in 1..340
    val now = priceClock(state)
    val c = MaterialTheme.colorScheme
    Row(Modifier.fillMaxWidth(), verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
        Text("候选与报价", Modifier.weight(1f), style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold)
        TextButton(onClick = onOpenPrice) { Text("查价格 ›") }
    }
    androidx.compose.foundation.lazy.LazyRow(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
        items(alternatives.size) { index ->
            val item = alternatives[index]
            val choice = current.priceChoice(item, now)
            val observed = choice.observed
            val quote = choice.quote
            Surface(modifier = Modifier.width(if(compact) 235.dp else 180.dp).heightIn(min = 127.dp), shape = RoundedCornerShape(15.dp),
                color = c.surface, border=androidx.compose.foundation.BorderStroke(1.dp,c.outlineVariant), onClick = onOpenPrice) {
                Column(Modifier.padding(13.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    Text(item.label, style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.Bold)
                    Text(when {
                        observed != null -> "¥ ${observed.amount.stripTrailingZeros().toPlainString()}"
                        quote != null -> "¥ ${quote.amount.stripTrailingZeros().toPlainString()}"
                        state.pricesLoading -> "报价读取中"
                        choice.problem != null -> choice.problem
                        state.pricesError != null -> "报价读取失败"
                        else -> "暂无公开报价"
                    }, style = if (observed != null || quote != null) MaterialTheme.typography.titleLarge else MaterialTheme.typography.bodyMedium,
                        color = c.tertiary, fontWeight = FontWeight.SemiBold)
                    val label = when {
                        observed != null -> listOfNotNull("京东", choice.spec.storage?.let { "$it GB" }, observed.label).joinToString(" · ")
                        quote != null -> quote.configuration ?: if (quote.quoteKind == "official_store") "官网整机价" else "公开网页标价"
                        else -> if(state.prices!=null && visiblePrices==null) "等待本轮报价报告" else "打开价格页查来源"
                    }
                    Text(label, color = c.onSurfaceVariant, style = MaterialTheme.typography.labelSmall)
                    if(observed!=null || quote!=null) Text("所示金额需核对配置与结算条件",style=MaterialTheme.typography.labelSmall)
                }
            }
        }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
fun PricePanel(state: AnalysisState, onReload: () -> Unit, onEvidence: (List<EvidenceRef>) -> Unit,
    onScreenshot: (String)->Unit = {}, darkTheme: Boolean = false, onCapture: () -> Unit = {},
    onReadJd: (Alternative) -> Unit = {}, readingJd: String? = null, readMessage: String? = null, onStopJd: () -> Unit = {}) {
    val result = state.result ?: return
    val clock = priceClock(state)
    val report=currentPricesFor(state)
    val visibleState=remember(state,report) { state.copy(prices=report?.copy(quotes=report.quotes.filter {
        it.refs.isNotEmpty() && result.declaredEvidence.containsAll(it.refs)
    })) }
    val compact=LocalDensity.current.fontScale>=1.3f || LocalConfiguration.current.screenWidthDp in 1..340
    val context = LocalContext.current
    val colors = MaterialTheme.colorScheme
    Column(Modifier.testTag("prices_panel"), verticalArrangement = Arrangement.spacedBy(12.dp)) {
        Row(Modifier.fillMaxWidth(), verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
            Text("报价与配置", Modifier.weight(1f), style = MaterialTheme.typography.headlineSmall, fontWeight = FontWeight.Bold)
            TextButton(onClick = onReload, enabled = !state.pricesLoading && !state.busy,
                modifier = Modifier.testTag("reload_reports")) { Text("重新查价") }
        }
        if (state.pricesLoading) LinearProgressIndicator(Modifier.fillMaxWidth().testTag("prices_loading"))
        state.pricesError?.let { Text(it, color = colors.error, modifier = Modifier.testTag("prices_error")) }
        readMessage?.let {
            Text(it, style = MaterialTheme.typography.bodyMedium)
            if (readingJd != null) TextButton(onClick = onStopJd) { Text("停止读取京东") }
        }
        if (!state.resultIsCurrent) {
            Text("正在更新商品资料。")
            return@Column
        }
        if(state.prices!=null && report==null) Text("报价报告不属于当前结果，等待本轮核价。",modifier=Modifier.testTag("price_version_mismatch"))
        if (result.alternatives.size > 1 && !state.pricesLoading) {
            val choices = result.alternatives.map { visibleState.priceChoice(it, clock) }
            val advice = priceGuidance(choices)
            Surface(Modifier.fillMaxWidth().testTag("price_comparison_check"), shape = RoundedCornerShape(16.dp),
                color = if (advice.isEmpty()) colors.surfaceContainer else colors.secondaryContainer) {
                Column(Modifier.padding(15.dp), verticalArrangement = Arrangement.spacedBy(5.dp)) {
                    Text(if (advice.isEmpty()) "标价参考 · 结算前核对" else "先核对，再比价",
                        style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold)
                    if (advice.isEmpty()) Text("逐项确认版本、库存和运费，实际支付金额以结算页为准。", style = MaterialTheme.typography.bodyMedium)
                    advice.forEach { Text(it, style = MaterialTheme.typography.bodyMedium) }
                }
            }
        }
        result.alternatives.forEach { option ->
            val quotes = report?.quotes.orEmpty().filter { it.productId == option.productId }
                .distinctBy { Triple(it.key, it.currency, it.configuration) }
            val observed = state.observedJdPrices[option.id]
            Surface(Modifier.fillMaxWidth(), color = colors.surface, shape = RoundedCornerShape(18.dp),
                border = androidx.compose.foundation.BorderStroke(1.dp, colors.outlineVariant)) {
                Column(Modifier.padding(15.dp), verticalArrangement = Arrangement.spacedBy(9.dp)) {
                    Text(option.label, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold)
                    if (observed != null) {
                        Text("¥ ${observed.amount.stripTrailingZeros().toPlainString()}", color = colors.tertiary,
                            style = MaterialTheme.typography.headlineSmall, fontWeight = FontWeight.Bold)
                        Text("京东 App · ${observed.label} · ${localTimestamp(observed.observedAt)}", style = MaterialTheme.typography.labelMedium)
                        Text("本机观察的页面金额，优惠资格与结算待核对。",style=MaterialTheme.typography.bodySmall)
                        if(!result.acceptsObservation(option,observed.title)) Text("页面配置与当前候选未核实一致，仅供参考。",color=colors.error)
                        if (!observed.recent(clock)) {
                            Text("历史页面价 · 请重新去京东核价", style = MaterialTheme.typography.labelLarge, color = colors.error)
                        }
                        Text(observed.title, style = MaterialTheme.typography.bodySmall, color = colors.onSurfaceVariant)
                    }
                    quotes.forEach { q ->
                        HorizontalDivider(color = colors.outlineVariant)
                        val tag=Modifier.fillMaxWidth().testTag("price_quote_${q.key}")
                        val invalid=q.blockReason(clock)!=null || q.conflictsWith(result,option) || q.refs.isEmpty() || !result.declaredEvidence.containsAll(q.refs)
                        val details: @Composable () -> Unit = {
                            Text(q.configuration ?: q.seller ?: "公开来源", style = MaterialTheme.typography.labelLarge)
                            if (!q.configuration.isNullOrBlank() && !q.seller.isNullOrBlank()) {
                                Text(q.seller, color = colors.onSurfaceVariant, style = MaterialTheme.typography.labelSmall)
                            }
                            Text("${if (q.quoteKind == "screenshot_claim") "截图上传" else "页面采集"} · ${localTimestamp(q.collectedAt)}",
                                style = MaterialTheme.typography.labelSmall, color = colors.onSurfaceVariant)
                        }
                        val amount: @Composable () -> Unit = {
                            Text("${if (q.currency == "CNY") "¥" else q.currency} ${q.amount.stripTrailingZeros().toPlainString()}",
                                color=if(invalid) colors.onSurfaceVariant else colors.onSurface,style=MaterialTheme.typography.titleLarge,
                                fontWeight=FontWeight.Bold,modifier=Modifier.testTag("price_amount_${q.key}"))
                        }
                        if(compact) Column(tag,verticalArrangement=Arrangement.spacedBy(4.dp)) { details();amount() }
                        else Row(tag,horizontalArrangement=Arrangement.spacedBy(8.dp),verticalAlignment=androidx.compose.ui.Alignment.CenterVertically) {
                            Column(Modifier.weight(1f)) { details() }
                            amount()
                        }
                        val reason = q.blockReason(clock) ?: when {
                            q.conflictsWith(result,option) -> "与所选配置不符，仅供参考"
                            q.refs.isEmpty() || !result.declaredEvidence.containsAll(q.refs) -> "此报价未纳入当前结果，仅供原页核查"
                            else -> null
                        }
                        Text(reason ?: q.statusText(clock), style = MaterialTheme.typography.bodySmall,
                            color = if (reason == null) colors.onSurfaceVariant else colors.error,
                            modifier = Modifier.testTag("price_status_${q.key}"))
                        FlowRow(horizontalArrangement = Arrangement.spacedBy(7.dp)) {
                            q.sourceUrl?.let { url -> TextButton(onClick = { showShoppingSource(context, url, darkTheme) }) { Text("商家原页") } }
                            if (q.refs.isNotEmpty()) TextButton(onClick = { onEvidence(q.refs) },
                                modifier = Modifier.testTag("price_evidence_${q.key}")) {
                                Text(if(result.declaredEvidence.containsAll(q.refs)) "价格依据" else "原始报价依据（未纳入比较）")
                            }
                            else Text("报价引用尚未核实",style=MaterialTheme.typography.bodySmall)
                            q.assetId?.let { id -> TextButton(onClick = { onScreenshot(id) },
                                modifier = Modifier.testTag("edit_screenshot_${id}")) { Text("核对截图") } }
                        }
                    }
                    if (observed == null && quotes.isEmpty() && !state.pricesLoading) {
                        Text(if (state.pricesError != null) "读取失败，可重新查价。"
                            else "未取得该配置的公开报价。", color = colors.onSurfaceVariant,
                            style = MaterialTheme.typography.bodyMedium, modifier = Modifier.testTag("prices_empty"))
                        if (!canCheckJdPhone(option.label)) TextButton(onClick = onCapture) { Text("从京东 App 读取页面价") }
                    }
                    if (canCheckJdPhone(option.label)) {
                        TextButton(onClick = { onReadJd(option) }, enabled = readingJd != option.id && !state.busy,
                            modifier = Modifier.testTag("read_jd_price_${option.id}")) { Text("去京东核价") }
                    }
                }
            }
        }
        report?.quotes?.let { BudgetPositionChart(it, state.resultBudget, result, clock, onEvidence) }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
internal fun ReviewPanel(state: AnalysisState, onReload: () -> Unit, onEvidence: (List<EvidenceRef>) -> Unit, onPlay: (ReviewClip, List<ReviewClip>) -> Unit) {
    val result = state.result ?: return
    var videos by rememberSaveable(result.id) { mutableStateOf(false) }
    DataPanel("测评资料", "review_navigation") {
        FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            FilterChip(selected = !videos, onClick = { videos = false }, label = { Text("测试数据") }, modifier = Modifier.testTag("review_data_view"))
            FilterChip(selected = videos, onClick = { videos = true }, label = { Text("视频资料") }, modifier = Modifier.testTag("review_videos_view"))
        }
    }
    if (videos) { VideoPanel(state, onReload, onPlay); return }
    var anc by rememberSaveable(result.id) { mutableStateOf("all") }
    var target by rememberSaveable(result.id) { mutableStateOf("") }
    val report=state.reviews?.takeIf { state.resultIsCurrent && reportMatchesResult(result,it.taskId,it.runId,it.revision) }
    val measurements = remember(report,result.id) { report?.measurements.orEmpty().filter {
        EvidenceRef(it.evidence.id,it.evidence.version) in result.declaredEvidence
    } }
    DataPanel("媒体实测", "reviews_panel") {
        Text("保留媒体、系统版本和测试口径；图形独立展示每条记录。充电输入能量曲线可在指标栏目查看。", style = MaterialTheme.typography.bodySmall)
        if (state.reviewsLoading) LinearProgressIndicator(Modifier.fillMaxWidth().testTag("reviews_loading"))
        state.reviewsError?.let { Text(it, color = MaterialTheme.colorScheme.error, modifier = Modifier.testTag("reviews_error")) }
        if (!state.resultIsCurrent) Text("正在更新商品资料，实测记录将在完成后展示。", style = MaterialTheme.typography.bodySmall)
        else if(state.reviews!=null && report==null) Text("测评记录不属于当前结果，等待本轮资料。",modifier=Modifier.testTag("review_version_mismatch"))
        else if (!state.reviewsLoading && state.reviewsError == null && measurements.isEmpty())
            Text("当前没有可与目标型号匹配的独立样机记录。可以补充受支持的测评原文；厂商标称不会混入此栏。", modifier = Modifier.testTag("reviews_empty"))
        if (state.reviewsError != null) TextButton(onClick = onReload) { Text("重试读取测评") }
        if (measurements.isNotEmpty()) {
            if (measurements.any { it.evidence.conditionValues["anc"] != null }) Row(Modifier.horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                listOf("all" to "全部状态", "on" to "降噪开启", "off" to "降噪关闭").forEach { (id,label) ->
                    FilterChip(selected = anc == id, onClick = { anc = id }, label = { Text(label) }, modifier = Modifier.testTag("review_filter_$id"))
                }
            }
            Row(Modifier.horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                FilterChip(selected = target.isEmpty(), onClick = { target = "" }, label = { Text("全部商品") }, modifier = Modifier.testTag("review_product_all"))
                result.alternatives.distinctBy { it.productId }.forEach { alt -> FilterChip(selected = target == alt.productId, onClick = { target = alt.productId; anc = "all" },
                    label = { Text(alt.label) }, modifier = Modifier.testTag("review_product_${alt.productId}")) }
            }
        }
    }
    if (!state.resultIsCurrent) return
    val filtered = remember(measurements,anc,target) { measurements.filter {
        (anc == "all" || it.evidence.conditionValues["anc"] == anc) && (target.isEmpty() || target in it.targets)
    } }
    if (measurements.isNotEmpty() && filtered.isEmpty()) DataPanel("筛选结果", "reviews_filtered_empty") { Text("该商品在这个条件下没有实测记录。") }
    filtered.forEach { record ->
        val evidence = record.evidence
        val label = result.alternatives.filter { it.productId in record.targets }.joinToString(" / ") { it.label }
        val cs = evidence.conditionValues
        DataPanel(label.ifBlank { evidence.sourceTitle }, "review_record_${evidence.id}") {
            Text(reviewMetricTitle(result, evidence),
                style = MaterialTheme.typography.labelLarge, color = MaterialTheme.colorScheme.primary)
            Text(measuredDuration(evidence.value), style = MaterialTheme.typography.headlineMedium, fontWeight = FontWeight.Bold,
                modifier = Modifier.testTag("review_value_${evidence.id}"))
            cs["publisher"]?.let { Text("发布者：$it",style=MaterialTheme.typography.bodySmall) }
            cs["test_protocol"]?.let { Text("测试方法：$it",style=MaterialTheme.typography.bodySmall) }
            cs["dataset_version"]?.let { Text("数据版本：$it",style=MaterialTheme.typography.bodySmall) }
            cs["test_configuration"]?.let { config ->
                Text("受测配置：$config。记录仅代表该样机。", style = MaterialTheme.typography.bodySmall)
            }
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
    val result=state.result ?: return
    val report=state.videos?.takeIf { reportMatchesResult(result,it.taskId,it.runId,it.revision) }
    if(state.videos!=null && report==null) {
        Text("视频资料不属于当前结果，等待本轮资料。")
        return
    }
    val clips = report?.videos.orEmpty().distinctBy { it.bvid }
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

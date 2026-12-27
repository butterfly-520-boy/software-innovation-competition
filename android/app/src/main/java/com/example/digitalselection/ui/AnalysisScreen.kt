package com.example.digitalselection.ui

import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.activity.result.PickVisualMediaRequest
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.saveable.rememberSaveableStateHolder
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.platform.LocalContext
import android.content.ClipboardManager
import android.content.Intent
import android.net.Uri
import androidx.compose.ui.Alignment
import kotlinx.coroutines.CancellationException
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.example.digitalselection.model.*
import com.example.digitalselection.ui.theme.WorkspaceLead
import com.example.digitalselection.ui.theme.WorkspaceBackdrop
import androidx.compose.foundation.BorderStroke
import com.example.digitalselection.offline.*
import kotlinx.coroutines.CoroutineScope
import com.example.digitalselection.data.IncomingShare
import com.example.digitalselection.data.readScreenshotBytes
import com.example.digitalselection.shopping.JD_PACKAGE
import com.example.digitalselection.shopping.JdReader
import java.math.BigDecimal
import java.net.URI
import kotlinx.coroutines.launch

@Composable
fun AnalysisScreen(controller: AnalysisCoordinator, baseUrl: String, onAddress: (String) -> Unit,
                   darkTheme: Boolean = false, onThemeToggle: () -> Unit = {},
                   initialScenario: DemoScenario = DemoScenario.SAME, autoAnalyze: Boolean = false,
                   offlineScope:String="default-local", live: Boolean = false, onMode: (Boolean) -> Unit = {}, incoming: IncomingShare? = null, incomingImage: Uri? = null, onClearShare: () -> Unit = {}, onImport: (IncomingShare) -> Unit = {}) {
    val state by controller.state.collectAsStateWithLifecycle()
    var query by rememberSaveable(controller) { mutableStateOf(incoming?.query ?: if (live) "" else "旅行拍摄，关注预算、便携和使用体验") }
    var budget by rememberSaveable(controller) { mutableStateOf(if (live) "" else "6000") }
    var resultTab by rememberSaveable { mutableIntStateOf(0) }
    var metricView by rememberSaveable { mutableIntStateOf(0) }
    var page by rememberSaveable(controller) { mutableStateOf(WorkspacePage.Shop) }
    var showNewResult by rememberSaveable(controller) { mutableStateOf(autoAnalyze) }
    var shelfAdding by rememberSaveable(controller) { mutableStateOf(false) }
    var shelfProductCount by rememberSaveable(controller) { mutableIntStateOf(0) }
    val shelfMessages = remember { SnackbarHostState() }
    var scenarioName by rememberSaveable { mutableStateOf(initialScenario.name) }
    val scenario = DemoScenario.valueOf(scenarioName)
    var showConnection by rememberSaveable { mutableStateOf(false) }
    val shelf = remember(controller) { ShelfSession() }
    var lastShelfTitle by rememberSaveable { mutableStateOf<String?>(null) }
    var showSearch by rememberSaveable(controller) { mutableStateOf(!live) }
    var showAgent by rememberSaveable { mutableStateOf(false) }
    var showAgentLink by remember(state.task?.id, state.result?.id, state.resultIsCurrent) { mutableStateOf(false) }
    var pendingRefs by remember(state.task?.id, state.result?.id, state.resultIsCurrent) { mutableStateOf<List<EvidenceRef>>(emptyList()) }
    val result = state.result
    val purchaseAdviceCache = remember(controller, result?.id) { mutableStateMapOf<BuyingPriority, AgentPurchaseAdvice>() }
    val context = LocalContext.current
    var showStores by remember { mutableStateOf(false) }
    var showManualImports by rememberSaveable { mutableStateOf(false) }
    var expandedSummary by rememberSaveable(result?.id) { mutableStateOf(false) }
    var needProductName by rememberSaveable { mutableStateOf(false) }
    var supplementaryName by rememberSaveable { mutableStateOf("") }
    var importError by remember { mutableStateOf<String?>(null) }
    val jdReader by JdReader.state.collectAsStateWithLifecycle()
    var quoteTarget by rememberSaveable(controller) { mutableStateOf<String?>(null) }
    var quoteResultId by rememberSaveable(controller) { mutableStateOf<String?>(null) }
    var quoteStartedAt by rememberSaveable(controller) { mutableLongStateOf(0L) }
    var quoteMessage by remember(controller) { mutableStateOf<String?>(null) }
    LaunchedEffect(quoteTarget, quoteStartedAt) {
        if (quoteTarget == null) return@LaunchedEffect
        kotlinx.coroutines.delay((quoteStartedAt + 300_000L - System.currentTimeMillis()).coerceIn(0L, 300_000L))
        quoteTarget = null
        quoteMessage = "本次核价已超时，请再点一次「去京东核价」。"
        JdReader.setMonitoring(false)
    }
    LaunchedEffect(quoteTarget, jdReader.products, state.result?.id, state.resultIsCurrent) {
        val id = quoteTarget ?: return@LaunchedEffect
        val expected = quoteResultId
        if (!state.resultIsCurrent || expected == null || state.result?.id != expected) {
            quoteTarget = null
            quoteMessage = "对比已更新，请重新选择要核价的商品。"
            JdReader.setMonitoring(false)
            return@LaunchedEffect
        }
        val latest = jdReader.products.firstOrNull()?.takeIf { it.capturedAt >= quoteStartedAt } ?: return@LaunchedEffect
        if (controller.recordJdPrice(id, latest, expected)) {
            quoteTarget = null
            quoteMessage = null
            JdReader.setMonitoring(false)
        } else {
            quoteMessage = "尚未读到匹配的整机价，请在详情页选定同一型号和容量，并确认价格可见。"
        }
    }
    fun startJdPriceLookup(option: Alternative) {
        if (!jdReader.connected) {
            page = WorkspacePage.Picks
            return
        }
        val itemUrl = state.task?.sources.orEmpty().firstNotNullOfOrNull { source ->
            if (source.platform == "jd" && result?.acceptsObservation(option, source.title.orEmpty()) == true) {
                JdCatalogRoutes.productUrl(source.url) ?: source.sku?.takeIf { it.matches(Regex("[0-9]{6,16}")) }
                    ?.let { "https://item.jd.com/$it.html" }
            } else null
        }
        val deviceApp = context.packageManager.getLaunchIntentForPackage(JD_PACKAGE)
        val detail = itemUrl?.let { Intent(Intent.ACTION_VIEW, Uri.parse(it)).setPackage(JD_PACKAGE) }
        quoteTarget = option.id
        quoteResultId = result?.id
        quoteStartedAt = System.currentTimeMillis()
        JdReader.setMonitoring(true)
        val opened = listOfNotNull(detail, deviceApp).any { intent -> runCatching { context.startActivity(intent) }.isSuccess }
        if (opened) {
            quoteMessage = "在京东打开${option.label}的商品详情，再返回这里看页面价。"
        } else {
            quoteTarget = null
            quoteMessage = "尚未打开京东 App。"
            JdReader.setMonitoring(false)
        }
    }
    fun importedLink(): IncomingShare? {
        val clip = context.getSystemService(ClipboardManager::class.java)?.primaryClip
        val text = clip?.takeIf { it.itemCount > 0 }?.getItemAt(0)?.coerceToText(context)?.toString().orEmpty()
        val value = IncomingShare.parse(text, origin = "clipboard")
        importError = if (value?.url == null) "请先在购物软件复制有效商品链接。" else null
        return value?.takeIf { it.url != null }
    }
    val offlineStore=remember(offlineScope){OfflineStore(context.filesDir,offlineScope)}
    var offlineOpen by remember { mutableStateOf(false) }
    val offlineScopeJob=rememberCoroutineScope()
    val phoneModel=remember { PhoneModel(context.applicationContext) }
    val offlineController=remember(offlineStore){OfflineController(offlineStore,phoneModel,offlineScopeJob)}
    var savedOffline by remember { mutableStateOf(false) }
    LaunchedEffect(state.result?.id,state.audit?.resultId,state.resultIsCurrent,state.observedJdPrices){
        savedOffline=false
        val r=state.result;val a=state.audit
        if(state.resultIsCurrent && r!=null && a!=null && r.id==a.resultId && r.mode=="live") {
            val observations = state.observedJdPrices
            savedOffline=runCatching { withContext(Dispatchers.IO){offlineStore.save(r,a,r.deviceChecks(observations))};true }.getOrDefault(false)
        }
    }
    DisposableEffect(phoneModel){onDispose{phoneModel.cancel();CoroutineScope(Dispatchers.IO).launch { phoneModel.unload() }}}
    val routeState = rememberSaveableStateHolder()
    val closeOffline = {
        offlineController.cancel()
        offlineOpen = false
    }
    BackHandler(enabled = offlineOpen || page != WorkspacePage.Shop) {
        if (offlineOpen) closeOffline() else page = WorkspacePage.Shop
    }
    if (offlineOpen) {
        OfflineScreen(offlineController, closeOffline, result?.id?.takeIf { savedOffline && state.resultIsCurrent }) { refs ->
            closeOffline()
            if (refs.size == 1) controller.openEvidence(refs.single()) else pendingRefs = refs.distinct()
        }
        return
    }
    val screenScope = rememberCoroutineScope()
    fun importImage(uri: Uri) {
        screenScope.launch {
            try {
                val (bytes, mime) = withContext(Dispatchers.IO) {
                    val resolver = context.contentResolver
                    val bytes = resolver.openInputStream(uri)?.use { readScreenshotBytes(it) } ?: error("图片无法读取")
                    bytes to (resolver.getType(uri)?.takeIf { it in listOf("image/png","image/jpeg","image/webp") }
                        ?: "application/octet-stream")
                }
                if (bytes.size > 10485760) {
                    importError = "截图不能超过10MB。"
                    return@launch
                }
                importError = null
                controller.importScreenshot(bytes, mime)
            } catch (cancelled: CancellationException) {
                throw cancelled
            } catch (error: Exception) {
                importError = "截图读取未完成：${error.message.orEmpty().take(80)}"
            }
        }
    }
    val screenshotPicker = rememberLauncherForActivityResult(ActivityResultContracts.PickVisualMedia()) { uri ->
        uri?.let(::importImage)
    }
    val openImagePicker = {
        screenshotPicker.launch(PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.ImageOnly))
    }
    val chooseEvidence: (List<EvidenceRef>) -> Unit = { refs ->
        if (refs.size == 1) controller.openEvidence(refs.first()) else pendingRefs = refs.distinct()
    }

    LaunchedEffect(controller) {
        controller.checkConnection()
        if (autoAnalyze && controller.state.value.task == null) controller.analyze(query, budget, initialScenario)
        else if (live && controller.state.value.task == null) controller.restoreLatest()
    }
    LaunchedEffect(state.task?.id,live) { controller.agent.attach(if(live)state.task?.id else null) }
    LaunchedEffect(result?.id, state.audit?.resultId, state.resultIsCurrent) {
        if (live && state.resultIsCurrent && result != null && state.audit?.resultId == result.id &&
            state.audit?.groups.orEmpty().any { it.records.map { record -> record.alternativeId }.distinct().size > 1 }) {
            controller.loadAuditTriage()
        }
    }
    LaunchedEffect(result?.id, state.resultIsCurrent) {
        if (result != null && state.resultIsCurrent) {
            if (showNewResult) {
                showSearch = false
                page = WorkspacePage.Compare
                resultTab = state.preferredResultTab
                metricView = 0
                showNewResult = false
            } else if (state.preferredResultTab != 0) {
                page = WorkspacePage.Compare
                resultTab = state.preferredResultTab
            }
        }
    }
    LaunchedEffect(state.run?.state) {
        if (state.run?.state == "needs_confirmation" && !(live && page == WorkspacePage.Shop) &&
            page != WorkspacePage.Compare) page = if (live) WorkspacePage.Picks else WorkspacePage.Shop
    }
    LaunchedEffect(shelfAdding, state.busy) {
        if (shelfAdding && !state.busy) {
            val message = state.error ?: when {
                state.run?.state == "needs_confirmation" -> "暂未识别商品，可在对比页管理已导入资料。"
                state.result?.alternatives.orEmpty().size > shelfProductCount -> "已加入对比"
                else -> "对比商品未增加，可查看已导入资料。"
            }
            if (shelfMessages.showSnackbar(message, actionLabel = "查看对比", withDismissAction = true) == SnackbarResult.ActionPerformed) {
                page = WorkspacePage.Compare
                resultTab = 0
            }
            shelfAdding = false
        }
    }

    val emptyComparison = result?.alternatives.isNullOrEmpty()
    LaunchedEffect(page, emptyComparison, resultTab) {
        if (page == WorkspacePage.Compare && emptyComparison && resultTab != 0) resultTab = 0
    }

    val resultVisible = page == WorkspacePage.Compare && !emptyComparison
    val listKey = if (resultVisible) "compare_$resultTab" else page.key
    Scaffold(
        containerColor = androidx.compose.ui.graphics.Color.Transparent,
        snackbarHost = { SnackbarHost(shelfMessages) },
        topBar = {
            Column {
                WorkspaceAppBar(page) { page = WorkspacePage.Tools }
                if (resultVisible) WorkspaceResultTabs(live, resultTab) { resultTab = it }
            }
        },
        bottomBar = { WorkspaceNavBar(page) { page = it } }
    ) { padding ->
        WorkspaceBackdrop(accent = page.accent) {
            routeState.SaveableStateProvider(listKey) {
                if (page == WorkspacePage.Shop && live) {
                    DigitalStorefront(controller, shelf, state.busy || state.screenshotBusy,
                        onProduct = { item ->
                            lastShelfTitle = item.title
                            shelfProductCount = state.result?.alternatives.orEmpty().size
                            shelfAdding = true
                            controller.importShared(IncomingShare(item.title, item.url, "catalog"), append = state.task != null)
                        },
                        onVideos = { page = WorkspacePage.Reviews },
                        onJdCapture = { page = WorkspacePage.Picks },
                        onBrowse = { JdCatalogActivity.launch(context, it, darkTheme) },
                        modifier = Modifier.fillMaxSize().padding(padding).consumeWindowInsets(padding).imePadding())
                } else LazyColumn(state = rememberLazyListState(), modifier = Modifier.fillMaxSize().padding(padding)
                    .consumeWindowInsets(padding).imePadding().testTag("analysis_screen"),
                    contentPadding = PaddingValues(start = 16.dp, top = 16.dp, end = 16.dp, bottom = 24.dp),
                    verticalArrangement = Arrangement.spacedBy(14.dp)) {
                    if (page == WorkspacePage.Picks || (page == WorkspacePage.Shop && !live)) {
                        if (live) {
                            item(key = "jd_workspace") {
                                LiveShoppingHome(state.task != null, state.busy || state.screenshotBusy, onSelect = { product ->
                                    showNewResult = true
                                    val title = product.title
                                    if (title != null) controller.selectJdProduct(title, product.displayedPrice, product.capturedAt, product.priceLabel)
                                    else product.frame?.let { controller.importScreenshot(it, "image/jpeg") }
                                }, onFrameEvidence = { frame -> controller.importScreenshot(frame, "image/jpeg") },
                                    onOther = { showManualImports = !showManualImports })
                            }
                            if (showManualImports || showSearch) item(key = "discovery_search") {
                                ShoppingEntry(showSearch, result != null, !state.busy && !state.screenshotBusy,
                                    { showSearch = true }, { importedLink()?.let(onImport) }, openImagePicker, { showStores = true })
                                importError?.let { Text(it, color = MaterialTheme.colorScheme.error, modifier = Modifier.testTag("paste_error")) }
                                if (!state.connected && !state.checking) {
                                    Text("资料服务未连接", color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodySmall)
                                }
                            }
                        } else item { Text("模拟演示 · 使用虚构资料", style = MaterialTheme.typography.labelMedium) }
                        if (result != null && !showSearch) item {
                            RecentComparison(result.alternatives.map { it.label }, state.restored) { page = WorkspacePage.Compare }
                        }
                        if (live && state.run?.state == "needs_confirmation") {
                            items(state.task?.sources.orEmpty(), key = { "attention_${it.id}" }) { source -> SourceCard(source, darkTheme, controller::reviewScreenshot) }
                        }
                        if (showSearch || !live) item(key = "discovery_form") {
                            Section("搜索与比较条件") {
                                if (live && !state.busy) TextButton(onClick = { showSearch = false }) { Text("收起搜索") }
                                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                    FilterChip(selected = live, onClick = { onMode(true) }, label = { Text("真实资料") })
                                    FilterChip(selected = !live, onClick = { onMode(false) }, label = { Text("模拟演示") })
                                }
                                OutlinedTextField(value = query, onValueChange = { query = it.take(500) }, label = { Text(if (live) "商品链接、型号或补充资料" else "产品名称或使用需求") },
                                    modifier = Modifier.fillMaxWidth().testTag("query_input"), minLines = 2, maxLines = 3)
                                if (!live) {
                                Text("演示场景（固定模拟资料）", style = MaterialTheme.typography.labelMedium)
                                Row(Modifier.horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                    DemoScenario.entries.forEach { option ->
                                        FilterChip(selected = scenario == option, onClick = { scenarioName = option.name }, label = { Text(option.label) })
                                    }
                                }
                                }
                                OutlinedTextField(value = budget, onValueChange = { budget = it.take(15) }, singleLine = true,
                                    label = { Text("整套购买预算 / CNY（可留空）") }, keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Decimal),
                                    modifier = Modifier.fillMaxWidth().testTag("budget_input"))
                                if (state.task != null) OutlinedButton(onClick = { showNewResult = true; controller.updateBudget(query, budget) }, enabled = !state.busy,
                                    modifier = Modifier.fillMaxWidth().testTag("recalculate_budget")) { Text("应用预算并重新分析") }
                                if (live && state.task != null) OutlinedButton(onClick = { showNewResult = true; controller.append(query) }, enabled = !state.busy && query.isNotBlank(), modifier = Modifier.fillMaxWidth().testTag("append_information")) { Text("补充资料并继续") }
                                Button(onClick = { showNewResult = true; controller.analyze(query, budget, scenario) }, modifier = Modifier.fillMaxWidth().testTag("start_analysis")) {
                                    Text(if (state.busy) "重新开始分析" else "开始分析")
                                }
                            }
                        }
                        if (state.error != null) item {
                            Surface(color = MaterialTheme.colorScheme.errorContainer, shape = RoundedCornerShape(12.dp)) {
                                Column(Modifier.fillMaxWidth().padding(16.dp)) {
                                    Text(state.error.orEmpty(), color = MaterialTheme.colorScheme.onErrorContainer)
                                    Row {
                                        TextButton(onClick = { controller.checkConnection() }) { Text("检查连接") }
                                        if (state.task != null) TextButton(onClick = { controller.resume() }) { Text("继续查看") }
                                    }
                                }
                            }
                        }
                        if (state.task != null && (state.busy || result == null || state.run?.state == "needs_confirmation")) item {
                            Section("分析状态") {
                                if (state.busy) LinearProgressIndicator(modifier = Modifier.fillMaxWidth())
                                Text(stateLabel(state.run?.state), fontWeight = FontWeight.SemiBold, modifier = Modifier.testTag("run_state"))
                                Text("${stageLabel(state.run?.stage)} · 输入版本 ${state.task?.revision}", style = MaterialTheme.typography.bodySmall)
                                if (state.busy) TextButton(onClick = controller::stopWaiting) { Text("停止等待") }
                                if (live && !state.busy) TextButton(onClick = controller::refresh, modifier = Modifier.testTag("retry_sources")) { Text("重试读取资料") }
                                state.run?.confirmations?.forEach { Text(it.message) }
                                if (live && state.run?.state == "needs_confirmation" && !state.busy) {
                                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                        Button(onClick = { supplementaryName = ""; needProductName = true },
                                            modifier = Modifier.testTag("supplement_product_name")) { Text("补充商品型号") }
                                        OutlinedButton(onClick = openImagePicker, enabled = !state.screenshotBusy) { Text("识别商品截图") }
                                    }
                                }
                                state.choices.forEach { product ->
                                    OutlinedButton(onClick = { controller.confirm(product) }, modifier = Modifier.fillMaxWidth()) { Text("使用 ${product.label}") }
                                }
                            }
                        }
                        if (live && result == null && state.run?.state != "needs_confirmation" && state.task?.sources?.isNotEmpty() == true) {
                            items(state.task!!.sources, key = { "pending_${it.id}" }) { source -> SourceCard(source, darkTheme, controller::reviewScreenshot) }
                        }
                    }
                    if (page == WorkspacePage.Reviews) {
                        if (live) item(key = "public_videos") {
                            val keywords = if (state.resultIsCurrent) result?.alternatives.orEmpty().map { it.label }
                                else listOfNotNull(lastShelfTitle)
                            PublicReviewShelf(controller, keywords) { clip, related ->
                                ReviewPlaybackActivity.launch(context, clip, darkTheme, related)
                            }
                        }
                        if (live && result != null && state.resultIsCurrent) item(key = "related_reviews") {
                            Section("本次商品 · ${result.alternatives.size} 款") {
                                Text(result.alternatives.joinToString(" · ") { it.label }, maxLines = 2, style = MaterialTheme.typography.bodyMedium)
                            }
                            Spacer(Modifier.height(12.dp))
                            ReviewPanel(state, controller::reloadReports, chooseEvidence) { clip, queue -> ReviewPlaybackActivity.launch(context, clip, darkTheme, queue) }
                        } else {
                            item(key = "no_product_reviews") {
                                Section(if (state.busy) "正在更新测评" else "选择商品后查看相关实测") {
                                    if (state.busy) LinearProgressIndicator(Modifier.fillMaxWidth())
                                    else TextButton(onClick = { page = WorkspacePage.Shop }) { Text("去京东选品") }
                                }
                            }
                        }
                        if (!live) item(key = "discovery_reviews") {
                            Text("公开示例", style = MaterialTheme.typography.titleMedium)
                            Spacer(Modifier.height(8.dp))
                            ReviewGrid(FeaturedReviews) { ReviewPlaybackActivity.launch(context, it, darkTheme, FeaturedReviews) }
                        }
                    }
                    if (page == WorkspacePage.Tools) {
                        item(key = "tools_lead") {
                            WorkspaceLead("资料与工具", if (state.connected) "资料服务已连接" else "资料服务待连接")
                        }
                        item(key = "settings") {
                            WorkspaceSettings(darkTheme, state.connected, onThemeToggle,
                                onConnection = { showConnection = true },
                                onJdCapture = { page = WorkspacePage.Picks },
                                onOtherInputs = { showManualImports = true; page = WorkspacePage.Picks })
                        }
                        item(key = "offline_tool") {
                            Section("手机离线核查") {
                                Text("检查存档中的配置、报价与测评方法。规则先查，手机模型可独立复核。", style = MaterialTheme.typography.bodySmall)
                                OutlinedButton(onClick = { offlineOpen = true }, modifier = Modifier.testTag("open_phone_offline")) {
                                    Text("打开离线档案")
                                }
                                if (savedOffline) Text("当前证据已保存到手机", style = MaterialTheme.typography.labelSmall, modifier = Modifier.testTag("offline_saved_notice"))
                            }
                        }
                        if (live && result != null && !showAgent) item(key = "agent_shortcut") {
                            Section("智能补查") {
                                OutlinedButton(onClick = { showAgent = true }, modifier = Modifier.testTag("open_agent_workspace")) {
                                    Text("补查当前对比")
                                }
                            }
                        }
                        if (live && result != null && showAgent) item(key = "agent_tool") {
                            AgentPanel(controller.agent, result, state.resultIsCurrent && !state.busy,
                                { page = WorkspacePage.Compare; controller.resume() },
                                { screenshotPicker.launch(PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.ImageOnly)) },
                                { showAgentLink = true })
                        } else if (!live || result == null) item {
                            Section("智能补查") {
                                Text("完成一次真实商品分析后，可按证据缺口补查。", style = MaterialTheme.typography.bodySmall)
                                TextButton(onClick = { page = WorkspacePage.Shop }) { Text("去选购") }
                            }
                        }
                    }
                    if (page == WorkspacePage.Compare && result == null) item {
                        Section(if (state.busy) "正在整理资料" else "暂无分析结果") {
                            if (state.busy) LinearProgressIndicator(Modifier.fillMaxWidth())
                            Text(if (state.busy) "可在候选页查看进度。" else "导入商品链接或输入型号后，在这里查看结果。")
                            TextButton(onClick = { page = WorkspacePage.Shop }) { Text("返回选购") }
                        }
                    }
                    if (live && page == WorkspacePage.Compare && resultTab == 0 && result != null &&
                        result.alternatives.isNotEmpty() && state.resultIsCurrent) {
                        item(key = "comparison_assistant") {
                            ComparisonAssistant(result, controller.agent, !state.busy && !state.screenshotBusy,
                                chooseEvidence, onPrice = { resultTab = 3 }, onLink = { showAgentLink = true },
                                onScreenshot = openImagePicker, onReload = controller::resume) {
                                BuyingAdvice(result, state, controller, purchaseAdviceCache, chooseEvidence) {
                                    showAgent = true
                                    page = WorkspacePage.Tools
                                }
                            }
                        }
                    }
                    if (live && page == WorkspacePage.Compare && (resultTab == 0 || emptyComparison)) {
                        item(key = "comparison_items") { ComparisonItems(state, controller) { page = WorkspacePage.Shop } }
                    }
                    if (page == WorkspacePage.Compare && result != null && result.alternatives.isNotEmpty()) {
                        if (resultTab != 0 && !state.resultIsCurrent) item {
                            Text("正在更新 · 当前显示上一版", color = MaterialTheme.colorScheme.tertiary)
                        }
                        if (resultTab == 0) {
                            if (live && state.resultIsCurrent) item(key = "candidate_quote_strip") {
                                Column {
                                    CandidatePriceStrip(state) { resultTab = 3 }
                                    TextButton(onClick = { metricView = 3; resultTab = 1 },
                                        modifier = Modifier.testTag("open_chip_efficiency")) { Text("查看芯片能效 ›") }
                                }
                            }
                            if (live && state.resultIsCurrent) item(key = "memory_storage_summary") {
                                PhoneMemoryComparison(state, chooseEvidence)
                            }
                            if (!live && state.resultIsCurrent) item(key = "buying_recommendation") {
                                BuyingAdvice(result, state, controller, purchaseAdviceCache, chooseEvidence) {
                                    showAgent = true
                                    page = WorkspacePage.Tools
                                }
                            } else if (!state.resultIsCurrent) item(key = "comparison_lead") {
                                WorkspaceLead("本次对比", "正在更新资料", side = result.alternatives.size.toString())
                            }
                            if (live && state.resultIsCurrent && savedOffline) item(key = "check_before_buying") {
                                OutlinedButton({ offlineOpen = true }, modifier = Modifier.fillMaxWidth().testTag("check_before_buying")) {
                                    Text("下单前核查 · 在手机上复核这份证据")
                                }
                            }
                            item(key = "workspace_summary") {
                                ResultOverview(state, live) { tab ->
                                    if (tab == 1) metricView = 2
                                    resultTab = tab
                                }
                            }
                            val shopSources = state.task?.sources.orEmpty().filter { it.platform in setOf("jd", "tmall", "taobao") && it.url != null }
                                .distinctBy { it.url }
                            if (live && shopSources.isNotEmpty()) item(key = "return_to_store") {
                                Section("商品原页") {
                                    shopSources.forEach { source ->
                                        OutlinedButton(onClick = {
                                            if (!openShoppingPage(context, source.url.orEmpty(), darkTheme)) importError = "手机无法打开这条商品链接。"
                                        }, modifier = Modifier.fillMaxWidth().testTag("return_to_store_${source.id}")) {
                                            Text(source.title ?: source.sku ?: "返回商城", maxLines = 1, overflow = androidx.compose.ui.text.style.TextOverflow.Ellipsis)
                                        }
                                    }
                                }
                            }
                            if (result.blocks.any { it is ResultBlock.Summary }) item(key = "analysis_notes") {
                                TextButton(onClick = { expandedSummary = !expandedSummary }) { Text(if (expandedSummary) "收起分析说明" else "展开分析说明") }
                            }
                            if (expandedSummary) items(result.blocks.filterIsInstance<ResultBlock.Summary>(), key = { "workspace_claims_${it.id}" }) { block ->
                                Section(block.title) {
                                    block.claims.forEach { Text(it, style = MaterialTheme.typography.bodyMedium) }
                                    if (block.refs.isNotEmpty()) TextButton(onClick = { chooseEvidence(block.refs) }) {
                                        Text("核查 ${block.refs.size} 项证据")
                                    }
                                }
                            }
                            item {
                                Section("管理本次对比") {
                                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                        TextButton(onClick = { showSearch = true; page = WorkspacePage.Picks }) { Text("修改条件") }
                                        if (live) TextButton(onClick = controller::refresh, enabled = !state.busy,
                                            modifier = Modifier.testTag("refresh_sources")) { Text("刷新资料") }
                                    }
                                    if (live) OutlinedButton(onClick = { importedLink()?.let { showNewResult = true; controller.importShared(it, append = true) } },
                                        enabled = !state.busy, modifier = Modifier.testTag("add_comparison_product")) {
                                        Text("粘贴另一个商品，加入对比")
                                    }
                                    importError?.let { Text(it, color = MaterialTheme.colorScheme.error, modifier = Modifier.testTag("paste_error")) }
                                    state.error?.let { Text(it, color = MaterialTheme.colorScheme.error) }
                                }
                            }
                        }
                        if (live && resultTab == 3) item {
                            Column(verticalArrangement = Arrangement.spacedBy(14.dp)) {
                                PricePanel(state, controller::refresh, chooseEvidence, controller::reviewScreenshot, darkTheme,
                                    onCapture = { page = WorkspacePage.Picks },
                                    onReadJd = ::startJdPriceLookup,
                                    readingJd = quoteTarget,
                                    readMessage = quoteMessage,
                                    onStopJd = {
                                        quoteTarget = null
                                        quoteMessage = null
                                        JdReader.setMonitoring(false)
                                    })
                            }
                        }
                        if (live && resultTab == 4) item {
                            Column(verticalArrangement = Arrangement.spacedBy(14.dp)) { ReviewPanel(state, controller::reloadReports, chooseEvidence) { clip, queue -> ReviewPlaybackActivity.launch(context, clip, darkTheme, queue) } }
                        }
                        if (resultTab == 2) item {
                            Section("原文证据索引") {
                                val refs = result.blocks.flatMap { block -> when (block) {
                                    is ResultBlock.Summary -> block.refs
                                    is ResultBlock.Metric -> block.data.flatMap { it.basis.refs }
                                    is ResultBlock.Curve -> block.series.flatMap { it.basis.refs }
                                    is ResultBlock.Matrix -> block.rows.flatMap { it.cells }.flatMap { it.basis.refs }
                                    else -> emptyList()
                                } }.distinct()
                                refs.forEachIndexed { index, ref -> TextButton(onClick = { controller.openEvidence(ref) }) { Text("原文记录 ${index + 1} · 查看数值、配置和来源") } }
                                if (refs.isEmpty()) Text("当前没有可引用的原文证据。")
                            }
                        }
                        if (live && resultTab == 2) {
                            items(state.task?.sources.orEmpty(), key = { "source_${it.id}" }) { source -> SourceCard(source, darkTheme, controller::reviewScreenshot) }
                        }
                        if (resultTab == 1) item {
                            Row(Modifier.horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                FilterChip(selected = metricView == 0, onClick = { metricView = 0 }, label = { Text("数值对比") }, modifier = Modifier.testTag("numeric_comparison_view"))
                                if (live) FilterChip(selected = metricView == 3, onClick = { metricView = 3 },
                                    label = { Text("芯片能效") }, modifier = Modifier.testTag("chip_efficiency_view"))
                                FilterChip(selected = metricView == 2, onClick = { metricView = 2 }, label = { Text("核对与缺口") }, modifier = Modifier.testTag("evidence_audit_view"))
                                FilterChip(selected = metricView == 1, onClick = { metricView = 1 }, label = { Text("配置差异") }, modifier = Modifier.testTag("identity_comparison_view"))
                            }
                            if (metricView == 0 && result.blocks.none { it is ResultBlock.Metric || it is ResultBlock.Curve }) Text("当前尚无可绘制的数值字段，请查看配置差异或来源说明。")
                            if (metricView == 3 && result.blocks.none { it is ResultBlock.Curve && it.metricId.startsWith("soc_efficiency_") }) {
                                Text("还没有可关联的芯片实测。可刷新资料以核对官网芯片与测试表。")
                                TextButton(onClick = controller::refresh, enabled = !state.busy) { Text("刷新资料") }
                            }
                        }
                        if(resultTab==1 && metricView==2) {
                            if (state.resultIsCurrent && state.audit?.resultId == result.id) {
                                state.audit?.let { audit -> item(key = "coverage_chart") {
                                    Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                                        EvidenceCoverage(audit) { controller.loadAuditTriage() }
                                        EvidenceFingerprint(result, audit, chooseEvidence)
                                    }
                                } }
                            }
                            if (state.audit != null && state.resultIsCurrent) item(key = "triage_${result.id}") {
                                ModelTriageCard(result, state, controller::loadAuditTriage, chooseEvidence)
                            }
                            item(key = "audit_${result.id}") {
                                EvidenceAuditPanel(state,chooseEvidence,controller::refresh,{screenshotPicker.launch(PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.ImageOnly))},{ query = ""; showSearch = true; page = WorkspacePage.Picks })
                            }
                        }
                        if (live && resultTab == 1 && metricView == 0 && state.resultIsCurrent) item(key = "memory_storage_metrics") {
                            PhoneMemoryComparison(state, chooseEvidence)
                        }
                        items(result.blocks.filter { block -> when (resultTab) {
                            0 -> false
                            1 -> when (metricView) {
                                0 -> block is ResultBlock.Metric || (block is ResultBlock.Curve && !block.metricId.startsWith("soc_efficiency_"))
                                1 -> block is ResultBlock.Matrix
                                3 -> block is ResultBlock.Curve && block.metricId.startsWith("soc_efficiency_")
                                else -> false
                            }
                            2 -> block is ResultBlock.Issues || block is ResultBlock.Unsupported
                            else -> false
                        } }, key = { it.id }) { block ->
                            when (block) {
                                is ResultBlock.Summary -> Unit
                                is ResultBlock.Metric -> SpecChart(block, result, state.resultBudget, chooseEvidence)
                                is ResultBlock.Curve -> MeasurementCurve(block, result, chooseEvidence)
                                is ResultBlock.Matrix -> ConfigurationGrid(block, result, chooseEvidence)
                                is ResultBlock.Issues -> Section(block.title) { block.messages.forEach { Text(it, color = MaterialTheme.colorScheme.tertiary) } }
                                is ResultBlock.Unsupported -> Section(block.title) { Text("此结果块暂不支持显示，请使用兼容版本。") }
                            }
                        }
                    }
                }
            }
        }
    }

    if (showAgentLink && live && result != null && state.resultIsCurrent) {
        AgentLinkDialog(enabled = !state.busy && !state.screenshotBusy,
            onCancel = { showAgentLink = false }) { link ->
            showAgentLink = false
            showNewResult = true
            page = WorkspacePage.Compare
            resultTab = 0
            controller.importShared(link, append = true)
        }
    }
    if (incoming != null) SharedProductDialog(
        incoming, canAppend = state.task != null, disabled = state.busy || state.screenshotBusy || state.checking,
        onNew = { showNewResult = true; page = WorkspacePage.Picks; controller.importShared(incoming, append = false); onClearShare() },
        onAppend = { showNewResult = true; page = WorkspacePage.Picks; controller.importShared(incoming, append = true); onClearShare() },
        onDismiss = onClearShare
    )
    if (incomingImage != null) AlertDialog(onDismissRequest = onClearShare, title = { Text("识别分享的截图") },
        text = { Text("截图会发送到配置的资料服务识别。提交前可核对框选文字和价格。") },
        confirmButton = { Button(onClick = { onClearShare(); page = WorkspacePage.Picks; importImage(incomingImage) },
            enabled = !state.busy && !state.screenshotBusy, modifier = Modifier.testTag("use_shared_screenshot")) { Text("识别截图") } },
        dismissButton = { TextButton(onClick = onClearShare) { Text("取消") } }
    )
    if (needProductName) AlertDialog(onDismissRequest = { needProductName = false }, title = { Text("补充商品型号") },
        text = {
            OutlinedTextField(supplementaryName, { supplementaryName = it.take(300) },
                modifier = Modifier.fillMaxWidth(), label = { Text("品牌、型号和配置") })
        }, confirmButton = {
            Button(onClick = {
                needProductName = false
                showNewResult = true
                controller.append(supplementaryName.trim())
            }, enabled = supplementaryName.trim().length >= 2 && !state.busy) { Text("继续当前分析") }
        }, dismissButton = { TextButton(onClick = { needProductName = false }) { Text("取消") } }
    )
    if (showStores) AlertDialog(onDismissRequest = { showStores = false }, title = { Text("选择商城") },
        text = { Column {
            Text("在商品页分享链接，或复制链接后回到本 App。")
            listOf("京东" to "https://m.jd.com/", "淘宝" to "https://m.taobao.com/").forEach { (name, url) ->
                TextButton(onClick = {
                    showStores = false
                    if (!openShoppingPage(context, url, darkTheme)) importError = "无法打开$name。"
                }) { Text("打开$name") }
            }
        } },
        confirmButton = { TextButton(onClick = { showStores = false }) { Text("取消") } }
    )
    if (showConnection) ConnectionDialog(baseUrl, onDismiss = { showConnection = false }, onSave = {
        showConnection = false
        if (it.trimEnd('/') == baseUrl.trimEnd('/')) controller.checkConnection() else onAddress(it)
    })
    if (pendingRefs.isNotEmpty()) AlertDialog(onDismissRequest = { pendingRefs = emptyList() }, title = { Text("选择核查记录") },
        text = { Column(Modifier.verticalScrollCompat()) { pendingRefs.forEachIndexed { index, ref ->
            TextButton(onClick = { pendingRefs = emptyList(); controller.openEvidence(ref) }) { Text("证据 ${index + 1} · 版本 ${ref.version}") }
        } } }, confirmButton = { TextButton(onClick = { pendingRefs = emptyList() }) { Text("关闭") } })
    if (state.screenshotDialog) ScreenshotReviewDialog(state,controller::closeScreenshot,controller::confirmScreenshot)
    if (state.evidenceDialog) AlertDialog(onDismissRequest = controller::closeEvidence, title = { Text("证据详情") },
        text = {
            Column(Modifier.verticalScrollCompat(), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                when {
                    state.evidenceLoading -> CircularProgressIndicator()
                    state.evidenceError != null -> Text(state.evidenceError.orEmpty())
                    state.evidence != null -> state.evidence?.let { evidence ->
                        val reviewedVersion=evidence.conditionValues["ocr_revision"]
                        Text(if(evidence.assetId!=null && reviewedVersion!=null) "用户截图 · 核对记录第${reviewedVersion}版" else "${evidence.sourceTitle} · v${evidence.version}", fontWeight = FontWeight.Bold)
                        Text(evidence.value?.display() ?: evidence.description)
                        if(evidence.assetId!=null) {
                            var fullImage by remember(evidence.id) { mutableStateOf(false) }
                            Text("用户截图 · 高亮框是这条证据对应的位置",style=MaterialTheme.typography.bodySmall)
                            ScreenshotPreview(state.evidenceImage,evidence.bbox,crop=!fullImage)
                            TextButton(onClick={fullImage=!fullImage},modifier=Modifier.testTag("toggle_evidence_image")) { Text(if(fullImage) "查看框选区域" else "查看完整截图") }
                        }
                        var technicalDetails by remember(evidence.id) { mutableStateOf(false) }
                        val technical=evidence.conditions.filter { it.contains("SHA256") || it.startsWith("OCR模型") || it.startsWith("图表格式") || it.startsWith("数据集版本") || it.startsWith("原始记录编号") }
                        evidence.conditions.filter { it !in technical && !(evidence.assetId!=null && it.startsWith("核对版本")) }.forEach { Text(it, style = MaterialTheme.typography.bodySmall) }
                        if(technical.isNotEmpty()) {
                            TextButton(onClick={technicalDetails=!technicalDetails},modifier=Modifier.testTag("toggle_evidence_technical")) { Text(if(technicalDetails) "收起技术记录" else "展开技术记录") }
                            if(technicalDetails) technical.forEach { Text(it,style=MaterialTheme.typography.bodySmall) }
                        }
                        Text(evidence.location, style = MaterialTheme.typography.bodySmall)
                        Text("资料类型：${evidenceTypeLabel(evidence.evidenceType)}", style = MaterialTheme.typography.bodySmall)
                        Text("核查状态：${if (evidence.reviewState == "reviewed" && evidence.assetId != null) "用户已核对" else if (evidence.reviewState == "reviewed") "已审核" else "待核对"}", style = MaterialTheme.typography.bodySmall)
                        evidence.sourceUrl?.let { url ->
                            Text(url, style = MaterialTheme.typography.bodySmall)
                            TextButton(onClick = { showShoppingSource(context, url, darkTheme) }) {
                                Text(if (JdCatalogRoutes.owns(url)) "在应用内查看京东原文" else "查看原文")
                            }
                        }
                    }
                }
            }
        }, confirmButton = { TextButton(onClick = controller::closeEvidence) { Text("关闭") } })
}

@Composable
private fun Modifier.verticalScrollCompat() = this.then(Modifier.verticalScroll(rememberScrollState()))

@Composable
private fun Section(title: String, content: @Composable ColumnScope.() -> Unit) {
    Card(Modifier.fillMaxWidth(), shape = MaterialTheme.shapes.large,
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface),
        border = BorderStroke(1.dp, MaterialTheme.colorScheme.outlineVariant)) {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            Text(title, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold)
            content()
        }
    }
}

@Composable
private fun SourceCard(source: SourceDocument, darkTheme: Boolean, onReview: (String)->Unit = {}) {
    val context = LocalContext.current
    Section(source.title ?: "${source.platform ?: "分享"}来源") {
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

@Composable
private fun ConnectionDialog(baseUrl: String, onDismiss: () -> Unit, onSave: (String) -> Unit) {
    var input by remember { mutableStateOf(baseUrl) }
    var error by remember { mutableStateOf<String?>(null) }
    AlertDialog(onDismissRequest = onDismiss, title = { Text("后端连接") }, text = {
        Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
            Text("USB 联调使用 http://127.0.0.1:8765，并保持电脑后端和端口映射运行。", style = MaterialTheme.typography.bodySmall)
            OutlinedTextField(value = input, onValueChange = { input = it }, label = { Text("服务根地址") }, singleLine = true)
            error?.let { Text(it, color = MaterialTheme.colorScheme.error) }
        }
    }, confirmButton = { TextButton(onClick = {
        val valid = runCatching { URI(input.trim()).let { it.scheme in listOf("http", "https") && it.host != null && it.userInfo == null && it.query == null && it.fragment == null } }.getOrDefault(false)
        if (valid) onSave(input.trim().trimEnd('/')) else error = "请输入有效的 HTTP/HTTPS 服务根地址"
    }) { Text("保存并连接") } }, dismissButton = { TextButton(onClick = onDismiss) { Text("取消") } })
}

private fun stateLabel(state: String?) = when (state) {
    "queued" -> "已提交，等待处理"; "running" -> "正在分析"; "succeeded" -> "分析完成"; "needs_confirmation" -> "需要确认商品与配置"
    "failed" -> "分析未完成"; "superseded" -> "执行批次已更新"; else -> "准备中"
}
private fun stageLabel(stage: String?) = when (stage) { "resolve" -> "识别商品"; "acquire" -> "收集资料"; "extract" -> "提取指标"; "analyze" -> "形成分析"; "complete" -> "结果已返回"; else -> "正在连接" }
private fun evidenceTypeLabel(type: String) = when (type) { "manufacturer_spec" -> "厂商标称"; "retailer_listing" -> "商城网页记录"; "media_report" -> "媒体报告"; "user_provided" -> "用户提供的资料"; "model_estimate" -> "模型估计"; "calculated" -> "程序计算"; else -> type }

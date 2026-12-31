package com.example.digitalselection.ui

import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.snapshots.SnapshotStateMap
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.unit.dp
import com.example.digitalselection.model.*
import com.example.digitalselection.ui.theme.WorkspaceLead

internal fun LazyListScope.comparisonItems(
    workspace: AnalysisWorkspace,
    archive: AnalysisArchive,
    lookup: JdPriceLookup,
    purchaseAdviceCache: SnapshotStateMap<BuyingPriority, AgentPurchaseAdvice>,
): Unit = with(workspace) {
    val emptyComparison = result?.alternatives.isNullOrEmpty()
    if (result == null) item {
        AnalysisSection(if (state.busy) "正在整理资料" else "暂无分析结果") {
            if (state.busy) LinearProgressIndicator(Modifier.fillMaxWidth())
            Text(if (state.busy) "可在候选页查看进度。" else "导入商品链接或输入型号后，在这里查看结果。")
            TextButton(onClick = { nav.page = WorkspacePage.Shop }) { Text("返回选购") }
        }
    }
    if (live && nav.resultTab == 0 && result != null &&
        result.alternatives.isNotEmpty() && state.resultIsCurrent) {
        item(key = "comparison_assistant") {
            ComparisonAssistant(result, controller.agent, !state.busy && !state.screenshotBusy,
                chooseEvidence, onPrice = { nav.resultTab = 3 }, onLink = { dialogs.showAgentLink = true },
                onScreenshot = images.openPicker, onReload = controller::resume,
                observations = state.observedJdPrices) {
                BuyingAdvice(result, state, controller, purchaseAdviceCache, chooseEvidence) {
                    nav.openAgent()
                }
            }
        }
    }
    if (live && (nav.resultTab == 0 || emptyComparison)) {
        item(key = "comparison_items") { ComparisonItems(state, controller) { nav.page = WorkspacePage.Shop } }
    }
    val current = result?.takeIf { it.alternatives.isNotEmpty() } ?: return@with
    if (nav.resultTab != 0 && !state.resultIsCurrent) item {
        Text("正在更新 · 当前显示上一版", color = MaterialTheme.colorScheme.tertiary)
    }
    when (nav.resultTab) {
        0 -> overviewItems(workspace, current, archive, purchaseAdviceCache)
        1 -> metricItems(workspace, current)
        2 -> sourceItems(workspace, current)
        3 -> if (live) item { CurrentPrices(workspace, lookup) }
        4 -> if (live) item {
            val context = LocalContext.current
            Column(verticalArrangement = Arrangement.spacedBy(14.dp)) {
                ReviewPanel(state, controller::reloadReports, chooseEvidence) { clip, queue ->
                    ReviewPlaybackActivity.launch(context, clip, darkTheme, queue)
                }
            }
        }
    }
    resultBlocks(workspace, current)
}

@Composable
private fun CurrentPrices(workspace: AnalysisWorkspace, lookup: JdPriceLookup): Unit = with(workspace) {
    Column(verticalArrangement = Arrangement.spacedBy(14.dp)) {
        PricePanel(
            state, controller::refresh, chooseEvidence, controller::reviewScreenshot, darkTheme,
            onCapture = { nav.page = WorkspacePage.Picks }, onReadJd = lookup.start,
            readingJd = lookup.target, readMessage = lookup.message, onStopJd = lookup.stop,
        )
    }
}

private fun LazyListScope.overviewItems(
    workspace: AnalysisWorkspace,
    current: AnalysisResult,
    archive: AnalysisArchive,
    purchaseAdviceCache: SnapshotStateMap<BuyingPriority, AgentPurchaseAdvice>,
): Unit = with(workspace) {
    if (live && state.resultIsCurrent) item(key = "candidate_quote_strip") {
        Column {
            CandidatePriceStrip(state) { nav.resultTab = 3 }
            TextButton(onClick = { nav.metricView = 3; nav.resultTab = 1 },
                modifier = Modifier.testTag("open_chip_efficiency")) { Text("查看芯片能效 ›") }
        }
    }
    if (live && state.resultIsCurrent) item(key = "memory_storage_summary") {
        PhoneMemoryComparison(state, chooseEvidence)
    }
    if (!live && state.resultIsCurrent) item(key = "buying_recommendation") {
        BuyingAdvice(current, state, controller, purchaseAdviceCache, chooseEvidence) {
            nav.openAgent()
        }
    } else if (!state.resultIsCurrent) item(key = "comparison_lead") {
        WorkspaceLead("本次对比", "正在更新资料", side = current.alternatives.size.toString())
    }
    if (live && state.resultIsCurrent && archive.saved) item(key = "check_before_buying") {
        OutlinedButton({ archive.open() }, modifier = Modifier.fillMaxWidth().testTag("check_before_buying")) {
            Text("下单前核查 · 在手机上复核这份证据")
        }
    }
    item(key = "workspace_summary") {
        ResultOverview(state, live) { tab ->
            if (tab == 1) nav.metricView = 2
            nav.resultTab = tab
        }
    }
    val shopSources = state.task?.sources.orEmpty().filter { it.platform in setOf("jd", "tmall", "taobao") && it.url != null }
        .distinctBy { it.url }
    if (live && shopSources.isNotEmpty()) item(key = "return_to_store") {
        val context = LocalContext.current
        AnalysisSection("商品原页") {
            shopSources.forEach { source ->
                OutlinedButton(onClick = {
                    if (!openShoppingPage(context, source.url.orEmpty(), darkTheme)) draft.importError = "手机无法打开这条商品链接。"
                }, modifier = Modifier.fillMaxWidth().testTag("return_to_store_${source.id}")) {
                    Text(source.title ?: source.sku ?: "返回商城", maxLines = 1, overflow = androidx.compose.ui.text.style.TextOverflow.Ellipsis)
                }
            }
        }
    }
    if (current.blocks.any { it is ResultBlock.Summary }) item(key = "analysis_notes") {
        TextButton(onClick = { nav.expandedSummary = !nav.expandedSummary }) { Text(if (nav.expandedSummary) "收起分析说明" else "展开分析说明") }
    }
    if (nav.expandedSummary) items(current.blocks.filterIsInstance<ResultBlock.Summary>(), key = { "workspace_claims_${it.id}" }) { block ->
        AnalysisSection(block.title) {
            block.claims.forEach { Text(it, style = MaterialTheme.typography.bodyMedium) }
            if (block.refs.isNotEmpty()) TextButton(onClick = { chooseEvidence(block.refs) }) {
                Text("核查 ${block.refs.size} 项证据")
            }
        }
    }
    item {
        AnalysisSection("管理本次对比") {
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                TextButton(onClick = { draft.showSearch = true; nav.page = WorkspacePage.Picks }) { Text("修改条件") }
                if (live) TextButton(onClick = controller::refresh, enabled = !state.busy,
                    modifier = Modifier.testTag("refresh_sources")) { Text("刷新资料") }
            }
            if (live) OutlinedButton(onClick = { images.clipboard()?.let { nav.showNewResult = true; controller.importShared(it, append = true) } },
                enabled = !state.busy, modifier = Modifier.testTag("add_comparison_product")) {
                Text("粘贴另一个商品，加入对比")
            }
            draft.importError?.let { Text(it, color = MaterialTheme.colorScheme.error, modifier = Modifier.testTag("paste_error")) }
            state.error?.let { Text(it, color = MaterialTheme.colorScheme.error) }
        }
    }
}

private fun LazyListScope.sourceItems(workspace: AnalysisWorkspace, current: AnalysisResult): Unit = with(workspace) {
    item {
        AnalysisSection("原文证据索引") {
            val refs = current.blocks.flatMap { block -> when (block) {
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
    if (live) {
        items(state.task?.sources.orEmpty(), key = { "source_${it.id}" }) { source -> AnalysisSourceCard(source, darkTheme, controller::reviewScreenshot) }
    }
}

private fun LazyListScope.metricItems(workspace: AnalysisWorkspace, current: AnalysisResult): Unit = with(workspace) {
    item {
        Row(Modifier.horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            FilterChip(selected = nav.metricView == 0, onClick = { nav.metricView = 0 }, label = { Text("数值对比") }, modifier = Modifier.testTag("numeric_comparison_view"))
            if (live) FilterChip(selected = nav.metricView == 3, onClick = { nav.metricView = 3 },
                label = { Text("芯片能效") }, modifier = Modifier.testTag("chip_efficiency_view"))
            FilterChip(selected = nav.metricView == 2, onClick = { nav.metricView = 2 }, label = { Text("核对与缺口") }, modifier = Modifier.testTag("evidence_audit_view"))
            FilterChip(selected = nav.metricView == 1, onClick = { nav.metricView = 1 }, label = { Text("配置差异") }, modifier = Modifier.testTag("identity_comparison_view"))
        }
        if (nav.metricView == 0 && current.blocks.none { it is ResultBlock.Metric || it is ResultBlock.Curve }) Text("当前尚无可绘制的数值字段，请查看配置差异或来源说明。")
        if (nav.metricView == 3 && current.blocks.none { it is ResultBlock.Curve && it.metricId.startsWith("soc_efficiency_") }) {
            Text("还没有可关联的芯片实测。可刷新资料以核对官网芯片与测试表。")
            TextButton(onClick = controller::refresh, enabled = !state.busy) { Text("刷新资料") }
        }
    }
    if (nav.metricView == 2) {
        if (state.resultIsCurrent && state.audit?.resultId == current.id) {
            state.audit?.let { audit -> item(key = "coverage_chart") {
                Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                    EvidenceCoverage(audit) { controller.loadAuditTriage() }
                    EvidenceFingerprint(current, audit, chooseEvidence)
                }
            } }
        }
        if (state.audit != null && state.resultIsCurrent) item(key = "triage_${current.id}") {
            ModelTriageCard(current, state, controller::loadAuditTriage, chooseEvidence)
        }
        item(key = "audit_${current.id}") {
            EvidenceAuditPanel(state,chooseEvidence,controller::refresh,images.openPicker,{ draft.query = ""; draft.showSearch = true; nav.page = WorkspacePage.Picks })
        }
    }
    if (live && nav.metricView == 0 && state.resultIsCurrent) item(key = "memory_storage_metrics") {
        PhoneMemoryComparison(state, chooseEvidence)
    }
}

private fun LazyListScope.resultBlocks(workspace: AnalysisWorkspace, current: AnalysisResult): Unit = with(workspace) {
    items(current.blocks.filter { block -> when (nav.resultTab) {
        0 -> false
        1 -> when (nav.metricView) {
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
            is ResultBlock.Metric -> SpecChart(block, current, state.resultBudget, chooseEvidence)
            is ResultBlock.Curve -> MeasurementCurve(block, current, chooseEvidence)
            is ResultBlock.Matrix -> ConfigurationGrid(block, current, chooseEvidence)
            is ResultBlock.Issues -> AnalysisSection(block.title) { block.messages.forEach { Text(it, color = MaterialTheme.colorScheme.tertiary) } }
            is ResultBlock.Unsupported -> AnalysisSection(block.title) { Text("此结果块暂不支持显示，请使用兼容版本。") }
        }
    }
}

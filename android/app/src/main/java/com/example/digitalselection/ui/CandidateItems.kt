package com.example.digitalselection.ui

import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import com.example.digitalselection.data.IncomingShare
import com.example.digitalselection.model.*

internal fun LazyListScope.candidateItems(
    workspace: AnalysisWorkspace,
    onMode: (Boolean) -> Unit,
    onImport: (IncomingShare) -> Unit,
): Unit = with(workspace) {
    if (live) {
        item(key = "jd_workspace") {
            LiveShoppingHome(state.task != null, state.busy || state.screenshotBusy, onSelect = { product ->
                nav.showNewResult = true
                val title = product.title
                if (title != null) controller.selectJdProduct(title, product.displayedPrice, product.capturedAt, product.priceLabel)
                else product.frame?.let { controller.importScreenshot(it, "image/jpeg") }
            }, onFrameEvidence = { frame -> controller.importScreenshot(frame, "image/jpeg") },
                onOther = { draft.showManualImports = !draft.showManualImports })
        }
        if (draft.showManualImports || draft.showSearch) item(key = "discovery_search") {
            ShoppingEntry(draft.showSearch, result != null, !state.busy && !state.screenshotBusy,
                { draft.showSearch = true }, { images.clipboard()?.let(onImport) }, images.openPicker, { dialogs.showStores = true })
            draft.importError?.let { Text(it, color = MaterialTheme.colorScheme.error, modifier = Modifier.testTag("paste_error")) }
            if (!state.connected && !state.checking) {
                Text("资料服务未连接", color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodySmall)
            }
        }
    } else item { Text("模拟演示 · 使用虚构资料", style = MaterialTheme.typography.labelMedium) }
    if (result != null && !draft.showSearch) item {
        Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
            if (!state.resultIsCurrent) Text("上次分析 · 本次资料尚未更新", color = MaterialTheme.colorScheme.tertiary, style = MaterialTheme.typography.labelMedium)
            RecentComparison(result.alternatives.map { it.label }, state.restored) { nav.page = WorkspacePage.Compare }
        }
    }
    if (live && state.run?.state == "needs_confirmation") {
        items(state.task?.sources.orEmpty(), key = { "attention_${it.id}" }) { source -> AnalysisSourceCard(source, darkTheme, controller::reviewScreenshot) }
    }
    if (draft.showSearch || !live) item(key = "discovery_form") {
        CandidateForm(workspace, onMode)
    }
    if (state.error != null) item { AnalysisError(state, controller) }
    if (state.task != null && (state.busy || result == null || state.run?.state == "needs_confirmation")) item {
        AnalysisProgress(workspace)
    }
    if (live && result == null && state.run?.state != "needs_confirmation" && state.task?.sources?.isNotEmpty() == true) {
        items(state.task!!.sources, key = { "pending_${it.id}" }) { source -> AnalysisSourceCard(source, darkTheme, controller::reviewScreenshot) }
    }
}

@Composable
private fun CandidateForm(workspace: AnalysisWorkspace, onMode: (Boolean) -> Unit): Unit = with(workspace) {
    AnalysisSection("搜索与比较条件") {
        if (live && !state.busy) TextButton(onClick = { draft.showSearch = false }) { Text("收起搜索") }
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            FilterChip(selected = live, onClick = { onMode(true) }, label = { Text("真实资料") })
            FilterChip(selected = !live, onClick = { onMode(false) }, label = { Text("模拟演示") })
        }
        OutlinedTextField(value = draft.query, onValueChange = { draft.query = it.take(500) }, label = { Text(if (live) "商品链接、型号或补充资料" else "产品名称或使用需求") },
            modifier = Modifier.fillMaxWidth().testTag("query_input"), minLines = 2, maxLines = 3)
        if (!live) {
        Text("演示场景（固定模拟资料）", style = MaterialTheme.typography.labelMedium)
        Row(Modifier.horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            DemoScenario.entries.forEach { option ->
                FilterChip(selected = draft.scenario == option, onClick = { draft.scenarioName = option.name }, label = { Text(option.label) })
            }
        }
        }
        OutlinedTextField(value = draft.budget, onValueChange = { draft.budget = it.take(15) }, singleLine = true,
            label = { Text("整套购买预算 / CNY（可留空）") }, keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Decimal),
            modifier = Modifier.fillMaxWidth().testTag("budget_input"))
        if (state.task != null) OutlinedButton(onClick = { nav.showNewResult = true; controller.updateBudget(draft.query, draft.budget) }, enabled = !state.busy,
            modifier = Modifier.fillMaxWidth().testTag("recalculate_budget")) { Text("应用预算并重新分析") }
        if (live && state.task != null) OutlinedButton(onClick = { nav.showNewResult = true; controller.append(draft.query) }, enabled = !state.busy && draft.query.isNotBlank(), modifier = Modifier.fillMaxWidth().testTag("append_information")) { Text("补充资料并继续") }
        Button(onClick = { nav.showNewResult = true; controller.analyze(draft.query, draft.budget, draft.scenario) },
            enabled = !state.busy && !state.screenshotBusy,
            modifier = Modifier.fillMaxWidth().testTag("start_analysis")) {
            Text(if (state.busy) "分析进行中" else if (state.task != null) "开始新的分析" else "开始分析")
        }
        if (state.task != null) Text("修改当前预算或补资料请使用上方入口；新分析不会把上一任务的资料冒充当前证据。", style = MaterialTheme.typography.bodySmall)
    }
}

@Composable
private fun AnalysisError(state: AnalysisState, controller: AnalysisCoordinator) {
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

@Composable
private fun AnalysisProgress(workspace: AnalysisWorkspace): Unit = with(workspace) {
    AnalysisSection("分析状态") {
        if (state.busy) LinearProgressIndicator(modifier = Modifier.fillMaxWidth())
        Text(stateLabel(state.run?.state), fontWeight = FontWeight.SemiBold, modifier = Modifier.testTag("run_state"))
        Text("${stageLabel(state.run?.stage)} · 输入版本 ${state.task?.revision}", style = MaterialTheme.typography.bodySmall)
        if (state.busy) TextButton(onClick = controller::stopWaiting) { Text("停止等待") }
        if (live && !state.busy) TextButton(onClick = controller::refresh, modifier = Modifier.testTag("retry_sources")) { Text("重试读取资料") }
        state.run?.confirmations?.forEach { Text(it.message) }
        if (live && state.run?.state == "needs_confirmation" && !state.busy) {
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Button(onClick = { draft.supplementaryName = ""; dialogs.needProductName = true },
                    modifier = Modifier.testTag("supplement_product_name")) { Text("补充商品型号") }
                OutlinedButton(onClick = images.openPicker, enabled = !state.screenshotBusy) { Text("识别商品截图") }
            }
        }
        state.choices.forEach { product ->
            OutlinedButton(onClick = { controller.confirm(product) }, modifier = Modifier.fillMaxWidth()) { Text("使用 ${product.label}") }
        }
    }
}

private fun stateLabel(state: String?) = when (state) {
    "queued" -> "已提交，等待处理"; "running" -> "正在分析"; "succeeded" -> "分析完成"; "needs_confirmation" -> "需要确认商品与配置"
    "failed" -> "分析未完成"; "superseded" -> "执行批次已更新"; else -> "准备中"
}
private fun stageLabel(stage: String?) = when (stage) { "resolve" -> "识别商品"; "acquire" -> "收集资料"; "extract" -> "提取指标"; "analyze" -> "形成分析"; "complete" -> "结果已返回"; else -> "正在连接" }

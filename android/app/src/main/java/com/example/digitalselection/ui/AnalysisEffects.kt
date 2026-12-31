package com.example.digitalselection.ui

import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.platform.LocalContext
import com.example.digitalselection.model.*
import com.example.digitalselection.offline.*
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

@Stable
internal class AnalysisArchive(
    val controller: OfflineController,
    val saved: Boolean,
    private val visible: MutableState<Boolean>,
) {
    val isOpen get() = visible.value
    fun open() { visible.value = true }
    fun close() {
        controller.cancel()
        visible.value = false
    }
}

@Composable
internal fun rememberAnalysisArchive(offlineScope: String, state: AnalysisState): AnalysisArchive {
    val context = LocalContext.current
    val visible = remember { mutableStateOf(false) }
    val offlineStore = remember(offlineScope) { OfflineStore(context.filesDir, offlineScope) }
    val scope = rememberCoroutineScope()
    val phoneModel = remember { PhoneModel(context.applicationContext) }
    val offline = remember(offlineStore) { OfflineController(offlineStore, phoneModel, scope) }
    var saved by remember { mutableStateOf(false) }
    LaunchedEffect(state.result?.id, state.audit?.resultId, state.resultIsCurrent, state.observedJdPrices) {
        saved = false
        val result = state.result ?: return@LaunchedEffect
        val audit = state.audit ?: return@LaunchedEffect
        if (state.resultIsCurrent && result.id == audit.resultId && result.mode == "live") {
            saved = runCatching {
                withContext(Dispatchers.IO) {
                    offlineStore.save(result, audit, result.deviceChecks(state.observedJdPrices))
                }
                true
            }.getOrDefault(false)
        }
    }
    DisposableEffect(phoneModel) {
        onDispose {
            phoneModel.cancel()
            CoroutineScope(Dispatchers.IO).launch { phoneModel.unload() }
        }
    }
    return AnalysisArchive(offline, saved, visible)
}

@Composable
internal fun AnalysisWorkspace.WatchAnalysis(
    initialScenario: DemoScenario,
    autoAnalyze: Boolean,
) {
    LaunchedEffect(controller) {
        controller.checkConnection()
        if (autoAnalyze && controller.state.value.task == null) controller.analyze(draft.query, draft.budget, initialScenario)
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
            if (nav.showNewResult) {
                draft.showSearch = false
                nav.toComparison(state.preferredResultTab)
                nav.metricView = 0
                nav.showNewResult = false
            } else if (state.preferredResultTab != 0) {
                nav.toComparison(state.preferredResultTab)
            }
        }
    }
    LaunchedEffect(state.run?.state) {
        if (state.run?.state == "needs_confirmation" && !(live && nav.page == WorkspacePage.Shop) &&
            nav.page != WorkspacePage.Compare) nav.page = if (live) WorkspacePage.Picks else WorkspacePage.Shop
    }
    val emptyComparison = result?.alternatives.isNullOrEmpty()
    LaunchedEffect(nav.page, emptyComparison, nav.resultTab, live) {
        if (nav.page == WorkspacePage.Compare) {
            val normalized = normalizedResultTab(live,nav.resultTab,!emptyComparison)
            if (nav.resultTab != normalized) nav.resultTab = normalized
        }
    }
}

@Composable
internal fun AnalysisWorkspace.WatchShelfSelection(
    selection: ShelfSelection, shelfMessages: SnackbarHostState,
) {
    val messages = rememberCoroutineScope()
    LaunchedEffect(selection.pending, state.busy, state.result?.id, state.resultIsCurrent, state.error) {
        val before = selection.pending ?: return@LaunchedEffect
        val task = state.task
        val currentResult = state.result
        val bound = state.resultIsCurrent && task != null && currentResult != null &&
            currentResult.taskId == task.id && currentResult.revision == task.revision &&
            currentResult.runId == task.run.id && task.latestResultId == currentResult.id
        val outcome = shelfImportOutcome(before,state.busy,task?.id,currentResult?.id,bound,
            state.run?.state,state.error,currentResult?.alternatives.orEmpty().map { it.id }.toSet())
        if (outcome == ShelfImportOutcome.Pending) return@LaunchedEffect
        val message = when (outcome) {
            ShelfImportOutcome.Error -> state.error ?: "资料尚未导入，请重试"
            ShelfImportOutcome.NeedsConfirmation -> "需要确认商品型号；请先核对已导入资料。"
            ShelfImportOutcome.ContextChanged -> "任务已切换，未将本次导入标为成功。"
            ShelfImportOutcome.Unverified -> "尚未取得当前任务的新结果；可继续查看资料。"
            ShelfImportOutcome.Added -> "已加入当前对比 · ${currentResult!!.alternatives.size} 个方案"
            ShelfImportOutcome.Unchanged -> "当前对比没有新增方案；可管理本次资料。"
            ShelfImportOutcome.Pending -> return@LaunchedEffect
        }
        val target = task?.id
        selection.pending = null
        messages.launch {
            shelfMessages.currentSnackbarData?.dismiss()
            val clicked = shelfMessages.showSnackbar(message,actionLabel="查看对比",withDismissAction=true)
            if (clicked == SnackbarResult.ActionPerformed && target != null && controller.state.value.task?.id == target)
                nav.toComparison()
        }
    }
}

package com.example.digitalselection.ui

import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import com.example.digitalselection.data.IncomingShare
import com.example.digitalselection.model.*

@Stable
internal class AnalysisNavigation(
    resultTab: MutableState<Int>,
    metricView: MutableState<Int>,
    page: MutableState<WorkspacePage>,
    showNewResult: MutableState<Boolean>,
    showAgent: MutableState<Boolean>,
    expandedSummary: MutableState<Boolean>,
) {
    var resultTab by resultTab
    var metricView by metricView
    var page by page
    var showNewResult by showNewResult
    var showAgent by showAgent
    var expandedSummary by expandedSummary

    fun toComparison(tab: Int = 0) {
        page = WorkspacePage.Compare
        resultTab = tab
    }

    fun openAgent() {
        showAgent = true
        page = WorkspacePage.Tools
    }
}

@Composable
internal fun rememberAnalysisNavigation(controller: AnalysisCoordinator, autoAnalyze: Boolean, result: AnalysisResult?) = AnalysisNavigation(
    resultTab = rememberSaveable(controller) { mutableIntStateOf(0) },
    metricView = rememberSaveable(controller) { mutableIntStateOf(0) },
    page = rememberSaveable(controller) { mutableStateOf(WorkspacePage.Shop) },
    showNewResult = rememberSaveable(controller) { mutableStateOf(autoAnalyze) },
    showAgent = rememberSaveable(controller) { mutableStateOf(false) },
    expandedSummary = rememberSaveable(result?.id) { mutableStateOf(false) },
)

@Stable
internal class CandidateDraft(
    query: MutableState<String>,
    budget: MutableState<String>,
    scenarioName: MutableState<String>,
    showSearch: MutableState<Boolean>,
    showManualImports: MutableState<Boolean>,
    supplementaryName: MutableState<String>,
    importError: MutableState<String?>,
) {
    var query by query
    var budget by budget
    var scenarioName by scenarioName
    var showSearch by showSearch
    var showManualImports by showManualImports
    var supplementaryName by supplementaryName
    var importError by importError
    val scenario get() = DemoScenario.valueOf(this.scenarioName)
}

@Composable
internal fun rememberCandidateDraft(
    controller: AnalysisCoordinator, live: Boolean, incoming: IncomingShare?, initialScenario: DemoScenario,
) = CandidateDraft(
    query = rememberSaveable(controller) { mutableStateOf(incoming?.query ?: if (live) "" else "旅行拍摄，关注预算、便携和使用体验") },
    budget = rememberSaveable(controller) { mutableStateOf(if (live) "" else "6000") },
    scenarioName = rememberSaveable(controller) { mutableStateOf(initialScenario.name) },
    showSearch = rememberSaveable(controller) { mutableStateOf(!live) },
    showManualImports = rememberSaveable(controller) { mutableStateOf(false) },
    supplementaryName = rememberSaveable(controller) { mutableStateOf("") },
    importError = remember(controller) { mutableStateOf<String?>(null) },
)

@Stable
internal class AnalysisDialogs(
    showConnection: MutableState<Boolean>,
    showAgentLink: MutableState<Boolean>,
    pendingRefs: MutableState<List<EvidenceRef>>,
    showStores: MutableState<Boolean>,
    needProductName: MutableState<Boolean>,
) {
    var showConnection by showConnection
    var showAgentLink by showAgentLink
    var pendingRefs by pendingRefs
    var showStores by showStores
    var needProductName by needProductName
}

@Composable
internal fun rememberAnalysisDialogs(state: AnalysisState) = AnalysisDialogs(
    showConnection = rememberSaveable { mutableStateOf(false) },
    showAgentLink = remember(state.task?.id, state.result?.id, state.resultIsCurrent) { mutableStateOf(false) },
    pendingRefs = remember(state.task?.id, state.result?.id, state.resultIsCurrent) { mutableStateOf<List<EvidenceRef>>(emptyList()) },
    showStores = remember { mutableStateOf(false) },
    needProductName = rememberSaveable { mutableStateOf(false) },
)

@Stable
internal class ShelfSelection(
    pending: MutableState<ShelfImportBaseline?>,
) {
    var pending by pending

    fun begin(state: AnalysisState) {
        pending = ShelfImportBaseline(state.task?.id,state.result?.id,state.result?.alternatives.orEmpty().map { it.id }.toSet())
    }
}

@Composable
internal fun rememberShelfSelection(controller: AnalysisCoordinator) = ShelfSelection(
    // A pending click is not durable task state. Do not restore a false success
    // after recreation; the real task and result are restored by the coordinator.
    pending = remember(controller) { mutableStateOf<ShelfImportBaseline?>(null) },
)

/** Scoped to this composition. Android resources and the result are never stored in saved state. */
internal class AnalysisWorkspace(
    val state: AnalysisState,
    val controller: AnalysisCoordinator,
    val live: Boolean,
    val darkTheme: Boolean,
    val nav: AnalysisNavigation,
    val draft: CandidateDraft,
    val dialogs: AnalysisDialogs,
    val images: ImageImport,
) {
    val result = state.result
    val chooseEvidence: (List<EvidenceRef>) -> Unit = { refs ->
        if (refs.size == 1) controller.openEvidence(refs.single())
        else dialogs.pendingRefs = refs.distinct()
    }
}

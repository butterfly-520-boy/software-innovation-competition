package com.example.digitalselection.ui

import android.net.Uri
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveableStateHolder
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.example.digitalselection.data.IncomingShare
import com.example.digitalselection.model.*
import com.example.digitalselection.offline.*
import com.example.digitalselection.ui.theme.WorkspaceBackdrop

@Composable
fun AnalysisScreen(
    controller: AnalysisCoordinator,
    baseUrl: String,
    onAddress: (String) -> Unit,
    darkTheme: Boolean = false,
    onThemeToggle: () -> Unit = {},
    initialScenario: DemoScenario = DemoScenario.SAME,
    autoAnalyze: Boolean = false,
    offlineScope: String = "default-local",
    live: Boolean = false,
    onMode: (Boolean) -> Unit = {},
    incoming: IncomingShare? = null,
    incomingImage: Uri? = null,
    onClearShare: () -> Unit = {},
    onImport: (IncomingShare) -> Unit = {},
) {
    val state by controller.state.collectAsStateWithLifecycle()
    val nav = rememberAnalysisNavigation(controller, autoAnalyze, state.result)
    val draft = rememberCandidateDraft(controller, live, incoming, initialScenario)
    val dialogs = rememberAnalysisDialogs(state)
    val selection = rememberShelfSelection(controller)
    val shelfMessages = remember(controller) { SnackbarHostState() }
    val shelf = remember(controller) { ShelfSession() }
    val purchaseAdviceCache = remember(controller, state.result?.id) {
        mutableStateMapOf<BuyingPriority, AgentPurchaseAdvice>()
    }
    val lookup = rememberJdPriceLookup(state, controller) { nav.page = WorkspacePage.Picks }
    val archive = rememberAnalysisArchive(offlineScope, state)
    val routeState = key(controller) { rememberSaveableStateHolder() }
    BackHandler(enabled = archive.isOpen || nav.page != WorkspacePage.Shop) {
        if (archive.isOpen) archive.close() else nav.page = WorkspacePage.Shop
    }
    if (archive.isOpen) {
        val preferred = state.result?.id?.takeIf { archive.saved && state.resultIsCurrent }
        OfflineScreen(archive.controller, archive::close, preferred) { refs ->
            archive.close()
            if (refs.size == 1) controller.openEvidence(refs.single()) else dialogs.pendingRefs = refs.distinct()
        }
        return
    }

    val workspace = AnalysisWorkspace(
        state, controller, live, darkTheme, nav, draft, dialogs, rememberImageImport(controller, draft),
    )
    workspace.WatchAnalysis(initialScenario, autoAnalyze)
    workspace.WatchShelfSelection(selection, shelfMessages)
    val hasComparison = !state.result?.alternatives.isNullOrEmpty()
    val showTabs = nav.page == WorkspacePage.Compare && hasComparison
    val resultTab = normalizedResultTab(live,nav.resultTab,hasComparison)
    val listKey = if (showTabs) "compare_$resultTab" else nav.page.key
    AnalysisScaffold(workspace, showTabs, shelfMessages) { padding ->
        routeState.SaveableStateProvider(listKey) {
            val modifier = Modifier.fillMaxSize().padding(padding).consumeWindowInsets(padding).imePadding()
            if (nav.page == WorkspacePage.Shop && live) {
                workspace.Storefront(shelf, selection, modifier)
            } else {
                LazyColumn(
                    state = rememberLazyListState(), modifier = modifier.testTag("analysis_screen"),
                    contentPadding = PaddingValues(start = 16.dp, top = 16.dp, end = 16.dp, bottom = 24.dp),
                    verticalArrangement = Arrangement.spacedBy(14.dp),
                ) {
                    when (nav.page) {
                        WorkspacePage.Shop, WorkspacePage.Picks -> candidateItems(workspace, onMode, onImport)
                        WorkspacePage.Reviews -> reviewItems(workspace)
                        WorkspacePage.Tools -> toolItems(workspace, archive, onThemeToggle)
                        WorkspacePage.Compare -> comparisonItems(workspace, archive, lookup, purchaseAdviceCache)
                    }
                }
            }
        }
    }
    workspace.ImportDialogs(incoming, incomingImage, onClearShare)
    workspace.ConnectionAndEvidenceDialogs(baseUrl, onAddress)
}

@Composable
private fun AnalysisScaffold(
    workspace: AnalysisWorkspace,
    showTabs: Boolean,
    messages: SnackbarHostState,
    content: @Composable (PaddingValues) -> Unit,
) {
    val nav = workspace.nav
    Scaffold(
        containerColor = androidx.compose.ui.graphics.Color.Transparent,
        snackbarHost = { SnackbarHost(messages) },
        topBar = {
            Column {
                WorkspaceAppBar(nav.page) { nav.page = WorkspacePage.Tools }
                if (showTabs) WorkspaceResultTabs(workspace.live, nav.resultTab) { nav.resultTab = it }
            }
        },
        bottomBar = { WorkspaceNavBar(nav.page) { nav.page = it } },
    ) { padding ->
        WorkspaceBackdrop(accent = nav.page.accent) { content(padding) }
    }
}

@Composable
private fun AnalysisWorkspace.Storefront(shelf: ShelfSession, selection: ShelfSelection, modifier: Modifier) {
    val context = LocalContext.current
    DigitalStorefront(
        controller, shelf, state.busy || state.screenshotBusy,
        onProduct = { item ->
            val latest = controller.state.value
            if (!latest.busy && !latest.screenshotBusy) {
                selection.begin(latest)
                controller.importShared(IncomingShare(item.title,item.url,"catalog"),append=latest.task != null)
            }
        },
        onVideos = { nav.page = WorkspacePage.Reviews },
        onJdCapture = { nav.page = WorkspacePage.Picks },
        onBrowse = { JdCatalogActivity.launch(context, it, darkTheme) },
        modifier = modifier,
    )
}

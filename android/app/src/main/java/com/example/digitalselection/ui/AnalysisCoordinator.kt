package com.example.digitalselection.ui

import com.example.digitalselection.data.*
import com.example.digitalselection.model.*
import kotlinx.coroutines.*
import kotlinx.coroutines.flow.*
import java.util.UUID
import java.time.Instant
import com.example.digitalselection.shopping.JdProduct

/** Owns request cancellation and revision checks; independent of Android for testing. */
class AnalysisCoordinator(private val api: ShoppingApi, private val scope: CoroutineScope) {
    private val mutable = MutableStateFlow(AnalysisState())
    val state = mutable.asStateFlow()
    val agent = AgentCoordinator(api, scope, ::adoptAgentAnalysis)

    private fun adoptAgentAnalysis(taskId: String, resultId: String) {
        val snapshot = state.value
        val job = agent.state.value.job ?: return
        if (snapshot.task?.id != taskId || snapshot.busy || job.taskId != taskId) return
        val visible = snapshot.result
        if (visible != null && visible.id != job.baseResultId && visible.id != resultId) return
        if (visible == null || visible.id != resultId || (job.expectedRunId != null && visible.runId != job.expectedRunId))
            resume()
    }
    private var active: Job? = null
    private val polling = AnalysisRun(api)
    private val reports = AnalysisReports(api, scope, mutable)
    private val documents = AnalysisDocuments(api, api, scope, mutable) { reset, tab, mutation ->
        start(reset, tab, keepDraft = true, create = mutation)
    }
    private var epoch = 0L
    private var connectionEpoch = 0L

    suspend fun loadStorefront(refresh: Boolean, page: Int) = api.storefront(refresh, page)
    suspend fun loadPurchaseAdvice(result: AnalysisResult, priority: String) = api.purchaseAdvice(result.taskId, result.id, priority)
    suspend fun publicVideoShelf(keyword: String, rank: Boolean, refresh: Boolean) = api.publicVideos(keyword, rank, refresh)

    fun checkConnection() {
        val request = ++connectionEpoch
        mutable.update { it.copy(checking = true) }
        scope.launch {
            try {
                val mode = api.checkConnection()
                if (request == connectionEpoch) mutable.update { it.copy(connected = true, checking = false, dataMode = mode, error = null) }
            } catch (e: Exception) {
                if (e is CancellationException) throw e
                if (request == connectionEpoch) mutable.update { it.copy(connected = false, checking = false, error = friendly(e)) }
            }
        }
    }

    fun analyze(query: String, budget: String, scenario: DemoScenario) {
        val amount = runCatching { parseBudget(budget) }.getOrElse { error ->
            mutable.update { it.copy(error = error.message) }; return
        }
        val key = UUID.randomUUID().toString()
        start(reset = true) { api.create(query.trim(), amount, scenario.wire, key) }
    }

    fun updateBudget(query: String, budget: String) {
        val task = state.value.task ?: return
        val amount = runCatching { parseBudget(budget) }.getOrElse { error ->
            mutable.update { it.copy(error = error.message) }; return
        }
        val key = UUID.randomUUID().toString()
        start(reset = false) { api.updateBudget(task, query, amount, key) }
    }

    fun selectJdProduct(name: String, displayedPrice: String? = null, capturedAt: Long = 0L, priceLabel: String? = null) {
        val snapshot = state.value
        if (snapshot.busy || snapshot.screenshotBusy || name.isBlank()) return
        val task = snapshot.task
        val key = UUID.randomUUID().toString()
        val observed = displayedPrice?.toBigDecimalOrNull()?.takeIf { it.signum() > 0 && capturedAt > 0 }
            ?.let { JdObservedPrice(it, name, Instant.ofEpochMilli(capturedAt).toString(), priceLabel ?: "页面显示价") }
        if (task == null) start(reset = true, observedPrice = observed) { api.create(name, null, DemoScenario.SAME.wire, key) }
        else start(reset = false, observedPrice = observed) { api.appendProduct(task, name, key) }
    }

    internal fun recordJdPrice(alternativeId: String, observation: JdProduct, resultId: String): Boolean {
        val title = observation.title ?: return false
        val amount = observation.displayedPrice?.toBigDecimalOrNull()?.takeIf { it.signum() > 0 } ?: return false
        val snapshot = state.value
        val result = snapshot.result?.takeIf { it.id == resultId && snapshot.resultIsCurrent } ?: return false
        val option = result.alternatives.singleOrNull { it.id == alternativeId } ?: return false
        if (!com.example.digitalselection.shopping.canCheckJdPhone(option.label) ||
            com.example.digitalselection.shopping.memorySpec(title).storage == null ||
            !result.acceptsObservation(option, title)) return false
        val value = JdObservedPrice(amount, title, Instant.ofEpochMilli(observation.capturedAt).toString(),
            observation.priceLabel ?: "页面显示价")
        if (!value.recent(Instant.now())) return false
        return mutable.compareAndSet(snapshot, snapshot.copy(observedJdPrices = snapshot.observedJdPrices + (alternativeId to value)))
    }

    fun importShared(share: IncomingShare, append: Boolean) {
        val snapshot = state.value
        if (snapshot.busy || snapshot.screenshotBusy) return
        val task = if (append) snapshot.task ?: return else null
        val key = UUID.randomUUID().toString()
        start(reset = task == null) { api.importShared(task, share, key) }
    }

    fun append(text: String) {
        val task = state.value.task ?: return
        if (text.isBlank()) { mutable.update { it.copy(error = "请先输入要补充的链接或文字。") }; return }
        val key = UUID.randomUUID().toString()
        start(reset = false) { api.append(task, text.trim(), key) }
    }

    fun confirm(product: Product) {
        val task = state.value.task ?: return
        val key = UUID.randomUUID().toString()
        start(reset = false) { api.confirm(task, product, key) }
    }

    fun resume() {
        val task = state.value.task ?: return
        start(reset = false) { api.task(task.id) }
    }

    fun refresh() {
        val task = state.value.task ?: return
        val key = UUID.randomUUID().toString()
        start(reset = false) { api.refresh(task, key) }
    }

    fun removeComparison(alternativeId: String? = null, inputIndex: Int? = null) {
        val snapshot = state.value
        val task = snapshot.task ?: return
        if (snapshot.busy || snapshot.screenshotBusy) return
        start(reset = false) { api.removeComparison(task, alternativeId, inputIndex, UUID.randomUUID().toString()) }
    }

    fun restoreLatest() {
        val expected = epoch
        scope.launch {
            try {
                val latest = api.latestTask()
                if (epoch == expected && !state.value.busy && state.value.task == null && latest != null) {
                    start(reset = true) { latest }
                    mutable.update { it.copy(restored = true) }
                }
            } catch (e: CancellationException) { throw e }
            catch (e: Exception) {
                if (epoch == expected && state.value.task == null) mutable.update { it.copy(error = friendly(e)) }
            }
        }
    }

    fun stopWaiting() {
        ++epoch; active?.cancel()
        mutable.update { it.copy(busy = false, error = "已停止等待。服务端任务可能继续，可点“继续查看”。") }
    }

    private fun start(
        reset: Boolean,
        preferredTab: Int = 0,
        observedPrice: JdObservedPrice? = null,
        keepDraft: Boolean = false,
        create: suspend () -> Task,
    ) {
        val before = state.value
        val expected = ++epoch
        active?.cancel()
        reports.cancel()
        if (keepDraft) documents.closeEvidence() else documents.cancelReads()
        mutable.update { it.beginAnalysis(reset, preferredTab, keepDraft) }
        active = scope.launch {
            var accepted = false
            try {
                withTimeout(90_000) {
                    val task = create()
                    ensureActive()
                    if (expected != epoch) return@withTimeout
                    accepted = true
                    mutable.update { it.copy(task = task, run = task.run, connected = true) }
                    val outcome = polling.await(task) { run ->
                        if (expected == epoch) mutable.update { it.copy(run = run) }
                    }
                    ensureActive()
                    if (expected == epoch) publish(outcome, observedPrice)
                }
            } catch (e: TimeoutCancellationException) {
                if (expected == epoch) mutable.update { it.copy(busy = false, error = "等待超过90秒，可稍后继续查看。") }
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                if (expected != epoch) return@launch
                if (!accepted) {
                    // Preserve the preceding comparison. A cancelled read can no longer clear loading flags.
                    mutable.update { before.copy(busy = false, error = friendly(e), screenshotBusy = false,
                        evidenceLoading = false, triageLoading = false) }
                    if (before.resultIsCurrent && before.dataMode == "live") reloadReports()
                } else {
                    val latest = if (e is ApiException && e.status == 412) currentTask() else null
                    ensureActive()
                    if (expected == epoch) mutable.update { it.copy(task = latest ?: it.task, busy = false, error = friendly(e)) }
                }
            }
        }
    }

    private suspend fun currentTask(): Task? {
        val task = state.value.task ?: return null
        return try {
            api.task(task.id).takeIf { it.id == task.id }
        } catch (cancelled: CancellationException) {
            throw cancelled
        } catch (_: Exception) {
            null
        }
    }

    private fun publish(outcome: RunOutcome, observedPrice: JdObservedPrice?) {
        when (outcome) {
            is RunOutcome.Completed -> {
                val (task, result) = outcome
                mutable.update { previous ->
                    previous.copy(
                        result = result, resultIsCurrent = true, dataMode = result.mode, busy = false,
                        task = task.copy(latestResultId = result.id, resultIsCurrent = true), resultBudget = task.budget,
                        observedJdPrices = result.rebindObservations(
                            previous.result?.alternatives.orEmpty(), previous.observedJdPrices, observedPrice,
                        ),
                    )
                }
                if (result.mode == "live") reloadReports()
            }
            is RunOutcome.NeedsConfirmation -> mutable.update {
                it.copy(task = outcome.task, choices = outcome.products, busy = false)
            }
        }
    }

    fun reloadReports() = reports.reload()
    fun loadAuditTriage() = reports.loadTriage()
    fun importScreenshot(bytes: ByteArray, mime: String) = documents.upload(bytes, mime)
    fun reviewScreenshot(assetId: String) = documents.review(assetId)
    fun confirmScreenshot(review: ScreenshotReview) = documents.confirm(review)
    fun closeScreenshot() = documents.closeScreenshot()
    fun openEvidence(ref: EvidenceRef) = documents.showEvidence(ref)
    fun closeEvidence() = documents.closeEvidence()
}

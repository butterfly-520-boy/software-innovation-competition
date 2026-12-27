package com.example.digitalselection.ui

import com.example.digitalselection.data.*
import com.example.digitalselection.model.*
import kotlinx.coroutines.*
import kotlinx.coroutines.flow.*
import java.io.IOException
import java.util.UUID
import java.time.Instant
import com.example.digitalselection.shopping.JdProduct

data class AnalysisState(
    val connected: Boolean = false, val checking: Boolean = false, val dataMode: String? = null,
    val busy: Boolean = false, val task: Task? = null, val run: Run? = null,
    val result: AnalysisResult? = null, val resultIsCurrent: Boolean = false,
    val resultBudget: String? = null,
    val videos: VideoReport? = null, val videosLoading: Boolean = false, val videosError: String? = null,
    val audit: EvidenceAuditReport? = null, val auditLoading:Boolean = false, val auditError:String? = null,
    val triage: AuditTriageReport? = null, val triageLoading: Boolean = false, val triageError: String? = null,
    val prices: PriceReport? = null, val reviews: ReviewReport? = null,
    val observedJdPrices: Map<String, JdObservedPrice> = emptyMap(),
    val pricesLoading: Boolean = false, val reviewsLoading: Boolean = false,
    val pricesError: String? = null, val reviewsError: String? = null,
    val choices: List<Product> = emptyList(), val error: String? = null, val restored: Boolean = false,
    val screenshotReport: ScreenshotReport? = null, val screenshotImage: ByteArray? = null, val screenshotDialog: Boolean = false,
    val screenshotBusy: Boolean = false, val screenshotError: String? = null, val evidenceImage: ByteArray? = null,
    val preferredResultTab: Int = 0,
    val evidence: Evidence? = null, val evidenceLoading: Boolean = false,
    val evidenceError: String? = null, val evidenceDialog: Boolean = false
)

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
    private var evidenceJob: Job? = null
    private var reportJob: Job? = null
    private var screenshotJob: Job? = null
    private var triageJob: Job? = null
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

    private suspend fun finalTask(task: Task): Task {
        if (task.dataMode != "live") return task
        val latest = api.task(task.id)
        if (latest.id != task.id || latest.revision != task.revision || latest.run.id != task.run.id)
            throw ContractException("任务已更新，请继续查看最新版本。")
        return latest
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

    private fun start(reset: Boolean, preferredTab: Int = 0, observedPrice: JdObservedPrice? = null, create: suspend () -> Task) {
        val before = state.value
        val previous = if (reset) emptyList() else state.value.result?.alternatives.orEmpty()
        active?.cancel(); val expected = ++epoch
        evidenceJob?.cancel(); reportJob?.cancel()
        triageJob?.cancel()
        mutable.update { it.copy(triage=null,triageLoading=false,triageError=null,audit=null,auditLoading=false,auditError=null,prices = null, reviews = null, videos = null, videosLoading = false, videosError = null, pricesLoading = false, reviewsLoading = false, pricesError = null, reviewsError = null) }
        mutable.update { it.copy(busy = true, preferredResultTab = preferredTab, error = null, choices = emptyList(), evidenceDialog = false,
            task = if (reset) null else it.task, run = if (reset) null else it.run,
            result = if (reset) null else it.result, resultIsCurrent = false, restored = if (reset) false else it.restored,
            observedJdPrices = if (reset) emptyMap() else it.observedJdPrices) }
        active = scope.launch {
            var mutationAccepted = false
            try {
                withTimeout(90_000) {
                    val task = create()
                    mutationAccepted = true
                    if (expected != epoch) return@withTimeout
                    mutable.update { it.copy(task = task, run = task.run, connected = true) }
                    var run = task.run
                    while (expected == epoch) {
                        if (run.taskId != task.id || run.revision != task.revision || run.id != task.run.id)
                            throw ContractException("任务版本已变化，旧结果不会覆盖当前页面，请继续查看最新任务")
                        mutable.update { it.copy(run = run) }
                        when (run.state) {
                            "succeeded" -> {
                                val resultId = run.resultId ?: throw ContractException("任务完成但缺少结果编号")
                                val latest = finalTask(task)
                                val result = api.result(task.id, resultId)
                                if (result.id != resultId || result.taskId != task.id || result.revision != task.revision || result.runId != run.id)
                                    throw ContractException("返回结果不属于当前任务版本，已停止展示")
                                if (expected == epoch) mutable.update {
                                    val matches = result.alternatives.associateWith { current -> previous.singleOrNull { current.sameListing(it) } }
                                    val added = result.alternatives.singleOrNull { current -> previous.none { current.sameListing(it) } }
                                    val prices = matches.mapNotNull { (current, old) ->
                                        old?.let { option -> it.observedJdPrices[option.id] }
                                            ?.takeIf { price -> result.acceptsObservation(current, price.title) }
                                            ?.let { price -> current.id to price }
                                    }.toMap()
                                    it.copy(result = result, resultIsCurrent = true,
                                        task = latest.copy(latestResultId = result.id, resultIsCurrent = true),
                                        resultBudget = task.budget, dataMode = result.mode, busy = false,
                                        observedJdPrices = if (added != null && observedPrice != null &&
                                            result.acceptsObservation(added, observedPrice.title)) prices + (added.id to observedPrice) else prices)
                                }
                                if (expected == epoch && result.mode == "live") reloadReports()
                                return@withTimeout
                            }
                            "needs_confirmation" -> {
                                val latest = finalTask(task)
                                val ids = run.confirmations.flatMap { it.productIds }.distinct()
                                val products = ids.map { api.product(it) }
                                if (expected == epoch) mutable.update { it.copy(task = latest, choices = products, busy = false) }
                                return@withTimeout
                            }
                            "failed" -> throw ApiException(0, "RUN_FAILED", run.issues.joinToString("；").ifBlank { "分析未完成，请重新尝试" })
                            "superseded" -> throw ContractException("这个执行批次已被新任务替代，请继续查看最新任务")
                        }
                        delay(run.pollAfterMs.coerceIn(100L, 5000L))
                        run = api.run(run.id)
                    }
                }
            } catch (e: TimeoutCancellationException) {
                if (expected == epoch) mutable.update { it.copy(busy = false, error = "等待超过90秒，可稍后继续查看。") }
            } catch (e: CancellationException) { throw e }
            catch (e: Exception) {
                if (expected == epoch) {
                    if (!mutationAccepted) {
                        mutable.update { before.copy(busy = false, error = friendly(e)) }
                        if (before.resultIsCurrent && before.dataMode == "live") reloadReports()
                        return@launch
                    }
                    if (e is ApiException && e.status == 412) {
                        val current = state.value.task?.let { runCatching { api.task(it.id) }.getOrNull() }
                        mutable.update { it.copy(task = current ?: it.task) }
                    }
                    mutable.update { it.copy(busy = false, error = friendly(e)) }
                }
            }
        }
    }

    fun reloadReports() {
        val task = state.value.task ?: return
        val result = state.value.result ?: return
        if (!state.value.resultIsCurrent || result.mode != "live") return
        val expected = epoch
        reportJob?.cancel()
        mutable.update { it.copy(auditLoading=true,auditError=null,pricesLoading = true, reviewsLoading = true, videosLoading = true, videosError = null, pricesError = null, reviewsError = null) }
        fun validate(id: String, run: String, revision: Int) {
            if (id != task.id || run != task.run.id || revision != task.revision) throw ContractException("资料已更新，请重新读取当前版本。")
        }
        reportJob = scope.launch {
            launch {
                try {
                    val report=api.audit(task.id,result.id);validate(report.taskId,report.runId,report.revision)
                    if(report.resultId!=result.id || report.groups.flatMap { it.records }.any { r -> result.alternatives.none { it.id==r.alternativeId } }) throw ContractException("核对记录不属于当前结果")
                    if(expected==epoch) mutable.update { it.copy(audit=report,auditLoading=false) }
                } catch(e:CancellationException){throw e}
                catch(e:Exception){if(expected==epoch) mutable.update { it.copy(audit=null,auditLoading=false,auditError=if(e is ApiException && e.status==404) "该旧结果没有核对记录，可以刷新分析。" else friendly(e)) }}
            }
            launch {
                try {
                    val report=api.videos(task.id)
                    validate(report.taskId,report.runId,report.revision)
                    val documents=task.sources.map { it.id }.toSet()
                    if (report.videos.any { it.documentId !in documents }) throw ContractException("视频来源不属于当前任务。")
                    if (expected == epoch) mutable.update { it.copy(videos=report,videosLoading=false) }
                } catch (e: CancellationException) { throw e }
                catch (e: Exception) { if (expected == epoch) mutable.update { it.copy(videos=null,videosLoading=false,videosError=friendly(e)) } }
            }
            launch {
                try {
                    val report = api.prices(task.id)
                    validate(report.taskId, report.runId, report.revision)
                    val docs = task.sources.map { it.id }.toSet()
                    if (report.quotes.any { it.documentId !in docs }) throw ContractException("报价不属于当前资料来源。")
                    if (expected == epoch) mutable.update { it.copy(prices = report, pricesLoading = false) }
                } catch (e: CancellationException) { throw e }
                catch (e: Exception) { if (expected == epoch) mutable.update { it.copy(prices = null, pricesLoading = false, pricesError = friendly(e)) } }
            }
            launch {
                try {
                    val report = api.reviews(task.id)
                    validate(report.taskId, report.runId, report.revision)
                    val products = result.alternatives.map { it.productId }.toSet()
                    if (report.measurements.any { it.targets.isEmpty() || !products.containsAll(it.targets) }) throw ContractException("实测记录不属于当前对比商品。")
                    if (expected == epoch) mutable.update { it.copy(reviews = report, reviewsLoading = false) }
                } catch (e: CancellationException) { throw e }
                catch (e: Exception) { if (expected == epoch) mutable.update { it.copy(reviews = null, reviewsLoading = false, reviewsError = friendly(e)) } }
            }
        }
    }

    fun importScreenshot(bytes: ByteArray,mime: String) {
        screenshotJob?.cancel()
        mutable.update { it.copy(screenshotDialog=true,screenshotBusy=true,screenshotError=null,screenshotReport=null,screenshotImage=null) }
        screenshotJob=scope.launch {
            try {
                val asset=api.uploadScreenshot(bytes,mime)
                val report=api.screenshot(asset,state.value.task?.id)
                val preview=api.screenshotPreview(asset)
                mutable.update { it.copy(screenshotReport=report,screenshotImage=preview,screenshotBusy=false) }
                val task=state.value.task;val key=UUID.randomUUID().toString()
                start(reset=task==null) { api.attachScreenshot(task,asset,report.revision,key) }
            } catch(e: CancellationException) { throw e }
            catch(e: Exception) { mutable.update { it.copy(screenshotBusy=false,screenshotError=friendly(e)) } }
        }
    }
    fun reviewScreenshot(assetId: String) {
        screenshotJob?.cancel();mutable.update { it.copy(screenshotDialog=true,screenshotBusy=true,screenshotError=null,screenshotReport=null,screenshotImage=null) }
        screenshotJob=scope.launch {
            try { val report=api.screenshot(assetId,state.value.task?.id,false);val image=api.screenshotPreview(assetId)
                mutable.update { it.copy(screenshotReport=report,screenshotImage=image,screenshotBusy=false) }
            } catch(e: CancellationException) { throw e }
            catch(e: Exception) { mutable.update { it.copy(screenshotBusy=false,screenshotError=friendly(e)) } }
        }
    }
    fun confirmScreenshot(review: ScreenshotReview) {
        val report=state.value.screenshotReport ?: return;val task=state.value.task ?: return
        screenshotJob?.cancel();mutable.update { it.copy(screenshotBusy=true,screenshotError=null) }
        screenshotJob=scope.launch {
            try { val updated=api.confirmScreenshot(task,report,review,UUID.randomUUID().toString())
                mutable.update { it.copy(screenshotDialog=false,screenshotBusy=false) }
                start(reset=false,preferredTab=3) { updated }
            } catch(e: CancellationException) { throw e }
            catch(e: Exception) {
                if(e is ApiException && e.status==412) {
                    val current=runCatching { api.task(task.id) }.getOrNull()
                    val latest=runCatching { api.screenshot(report.assetId,task.id,false) }.getOrNull()
                    mutable.update { it.copy(task=current ?: it.task,screenshotReport=latest ?: it.screenshotReport,screenshotBusy=false,screenshotError="资料版本已更新，请按最新记录重新核对。") }
                    if(current!=null) start(reset=false) { current }
                } else mutable.update { it.copy(screenshotBusy=false,screenshotError=friendly(e)) }
            }
        }
    }
    fun closeScreenshot() { screenshotJob?.cancel();mutable.update { it.copy(screenshotDialog=false,screenshotBusy=false) } }

    fun loadAuditTriage() {
        val result = state.value.result ?: return
        if (!state.value.resultIsCurrent || state.value.triageLoading) return
        val requestEpoch = epoch
        mutable.update { it.copy(triageLoading = true, triageError = null) }
        triageJob = scope.launch {
            try {
                val report = api.auditTriage(result.taskId, result.id)
                if (report.taskId != result.taskId || report.resultId != result.id) {
                    throw ContractException("辅助核查与当前结果版本不一致")
                }
                if (requestEpoch == epoch) mutable.update { it.copy(triage = report, triageLoading = false) }
            } catch (cancelled: CancellationException) {
                throw cancelled
            } catch (_: Exception) {
                if (requestEpoch == epoch) mutable.update {
                    it.copy(triageLoading = false, triageError = "辅助核查暂不可用。可以继续查看下方核对记录。")
                }
            }
        }
    }

    fun openEvidence(ref: EvidenceRef) {
        val task = state.value.task ?: return
        evidenceJob?.cancel()
        mutable.update { it.copy(evidenceDialog = true, evidenceLoading = true, evidence = null, evidenceError = null, evidenceImage = null) }
        evidenceJob = scope.launch {
            try {
                val evidence = api.evidence(task.id, ref)
                ensureActive()
                if (evidence.id != ref.id || evidence.version != ref.version)
                    throw ContractException("原始记录与引用版本不一致，请刷新后重新核对。")
                mutable.update { it.copy(evidence=evidence) }
                val image=evidence.assetId?.let { runCatching { api.screenshotPreview(it) }.getOrElse { error -> if(error is CancellationException) throw error; null } }
                ensureActive()
                mutable.update { it.copy(evidence = evidence, evidenceImage=image, evidenceLoading = false) }
            } catch (e: CancellationException) { throw e }
            catch (e: Exception) { ensureActive(); mutable.update { it.copy(evidenceLoading = false, evidenceError = friendly(e)) } }
        }
    }
    fun closeEvidence() { evidenceJob?.cancel(); mutable.update { it.copy(evidenceDialog = false) } }

    private fun friendly(error: Exception): String = when {
        error is ApiException && error.status == 412 -> "任务条件已更新，请核查后再修改，或继续查看最新任务。"
        error is ApiException && error.status == 404 -> "任务或证据当前不可用，请检查任务记录或重新提交。"
        error is ApiException -> error.message ?: "接口请求失败"
        error is ContractException || error is IllegalArgumentException -> error.message ?: "接口数据格式不正确"
        error is IOException -> "无法连接后端：请确认 VS Code 后端正在运行，并重新执行 USB 端口映射。"
        else -> "分析暂未完成，请重试。${error.message.orEmpty().take(100)}"
    }
}

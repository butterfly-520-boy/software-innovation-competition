package com.example.digitalselection.ui

import com.example.digitalselection.data.AnalysisReportsApi
import com.example.digitalselection.data.ApiException
import com.example.digitalselection.data.ContractException
import com.example.digitalselection.model.*
import kotlinx.coroutines.*
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.update

/** Fetch comparable evidence independently. A failed video endpoint must not erase prices. */
internal class AnalysisReports(
    private val api: AnalysisReportsApi,
    private val scope: CoroutineScope,
    private val state: MutableStateFlow<AnalysisState>,
) {
    private var loading: Job? = null
    private var triage: Job? = null

    fun cancel() {
        loading?.cancel()
        triage?.cancel()
    }

    fun reload() {
        val snapshot = state.value
        val task = snapshot.task ?: return
        val result = snapshot.result ?: return
        if (!snapshot.resultIsCurrent || result.mode != "live") return
        val documents = task.sources.map { it.id }.toSet()
        val products = result.alternatives.map { it.productId }.toSet()
        val alternatives = result.alternatives.map { it.id }.toSet()
        loading?.cancel()
        state.update {
            it.copy(auditLoading = true, auditError = null, pricesLoading = true, pricesError = null,
                reviewsLoading = true, reviewsError = null, videosLoading = true, videosError = null)
        }
        loading = scope.launch {
            load(result, { api.audit(task.id, result.id) },
                validate = {
                    task.checkVersion(it.taskId, it.runId, it.revision)
                    if (it.resultId != result.id || it.groups.any { g -> g.records.any { r -> r.alternativeId !in alternatives } })
                        throw ContractException("核对记录不属于当前结果")
                },
                publish = { report, error -> copy(audit = report, auditLoading = false, auditError =
                    if (error is ApiException && error.status == 404) "该旧结果没有核对记录，可以刷新分析。"
                    else error?.let(::friendly)) })
            load(result, { api.videos(task.id) },
                validate = {
                    task.checkVersion(it.taskId, it.runId, it.revision)
                    if (it.videos.any { video -> video.documentId !in documents })
                        throw ContractException("视频来源不属于当前任务。")
                },
                publish = { report, error -> copy(videos = report, videosLoading = false, videosError = error?.let(::friendly)) })
            load(result, { api.prices(task.id) },
                validate = {
                    task.checkVersion(it.taskId, it.runId, it.revision)
                    if (it.quotes.any { quote -> quote.documentId !in documents })
                        throw ContractException("报价不属于当前资料来源。")
                },
                publish = { report, error -> copy(prices = report, pricesLoading = false, pricesError = error?.let(::friendly)) })
            load(result, { api.reviews(task.id) },
                validate = {
                    task.checkVersion(it.taskId, it.runId, it.revision)
                    if (it.measurements.any { row -> row.targets.isEmpty() || !products.containsAll(row.targets) })
                        throw ContractException("实测记录不属于当前对比商品。")
                },
                publish = { report, error -> copy(reviews = report, reviewsLoading = false, reviewsError = error?.let(::friendly)) })
        }
    }

    fun loadTriage() {
        val snapshot = state.value
        val result = snapshot.result ?: return
        if (!snapshot.resultIsCurrent || snapshot.triageLoading) return
        state.update { it.copy(triageLoading = true, triageError = null) }
        triage = scope.load(result, { api.auditTriage(result.taskId, result.id) },
            validate = {
                if (it.taskId != result.taskId || it.resultId != result.id)
                    throw ContractException("辅助核查与当前结果版本不一致")
            },
            publish = { report, error ->
                if (error == null) copy(triage = report, triageLoading = false)
                else copy(triageLoading = false, triageError = "辅助核查暂不可用。可以继续查看下方核对记录。")
            })
    }

    private fun Task.checkVersion(taskId: String, runId: String, taskRevision: Int) {
        if (taskId != id || runId != run.id || taskRevision != revision)
            throw ContractException("资料已更新，请重新读取当前版本。")
    }

    private fun <T> CoroutineScope.load(
        expected: AnalysisResult,
        fetch: suspend () -> T,
        validate: (T) -> Unit,
        publish: AnalysisState.(T?, Exception?) -> AnalysisState,
    ): Job = launch {
        val outcome: Pair<T?, Exception?> = try {
            fetch().also(validate) to null
        } catch (cancelled: CancellationException) {
            throw cancelled
        } catch (failure: Exception) {
            null to failure
        }
        // Concurrent reloads of one result share the same revision. A cancelled read may
        // still return (e.g. a non-cooperative provider), including an exception.
        ensureActive()
        state.update { current ->
            if (current.resultIsCurrent && current.result === expected && isActive) current.publish(outcome.first, outcome.second) else current
        }
    }
}

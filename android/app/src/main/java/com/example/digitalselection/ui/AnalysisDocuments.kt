package com.example.digitalselection.ui

import com.example.digitalselection.data.*
import com.example.digitalselection.model.*
import java.util.UUID
import kotlinx.coroutines.*
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.update

/** Evidence reads and OCR drafts share the same task, but have independent cancellation. */
internal class AnalysisDocuments(
    private val reads: TaskReader,
    private val images: ScreenshotApi,
    private val scope: CoroutineScope,
    private val state: MutableStateFlow<AnalysisState>,
    private val analyze: (reset: Boolean, tab: Int, mutation: suspend () -> Task) -> Unit,
) {
    private var evidenceJob: Job? = null
    private var screenshotJob: Job? = null

    fun cancelReads() {
        evidenceJob?.cancel()
        screenshotJob?.cancel()
    }

    fun showEvidence(ref: EvidenceRef) {
        val task = state.value.task ?: return
        evidenceJob?.cancel()
        state.update { it.copy(evidenceDialog = true, evidenceLoading = true,
            evidence = null, evidenceError = null, evidenceImage = null) }
        evidenceJob = scope.launch {
            try {
                val evidence = reads.evidence(task.id, ref)
                ensureActive()
                if (evidence.id != ref.id || evidence.version != ref.version)
                    throw ContractException("原始记录与引用版本不一致，请刷新后重新核对。")
                state.update { it.copy(evidence = evidence) }
                val preview = evidence.assetId?.let { optional { images.screenshotPreview(it) } }
                ensureActive()
                state.update { it.copy(evidenceImage = preview, evidenceLoading = false) }
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                ensureActive()
                state.update { it.copy(evidenceLoading = false, evidenceError = friendly(e)) }
            }
        }
    }

    fun closeEvidence() {
        evidenceJob?.cancel()
        state.update { it.copy(evidenceDialog = false, evidenceLoading = false) }
    }

    fun upload(bytes: ByteArray, mime: String) = loadScreenshot(true) { images.uploadScreenshot(bytes, mime) }

    fun review(assetId: String) = loadScreenshot(false) { assetId }

    private fun loadScreenshot(attach: Boolean, asset: suspend () -> String) {
        val task = state.value.task
        screenshotJob?.cancel()
        state.update { it.copy(screenshotDialog = true, screenshotBusy = true, screenshotError = null,
            screenshotReport = null, screenshotImage = null) }
        screenshotJob = scope.launch {
            try {
                val assetId = asset()
                ensureActive()
                val report = images.screenshot(assetId, task?.id, extract = attach)
                ensureActive()
                if (report.assetId != assetId) throw ContractException("截图识别记录与所选资料不一致。")
                val preview = images.screenshotPreview(assetId)
                ensureActive()
                state.update { it.copy(screenshotReport = report, screenshotImage = preview, screenshotBusy = false) }
                if (attach) {
                    val key = UUID.randomUUID().toString()
                    analyze(task == null, 0) { images.attachScreenshot(task, assetId, report.revision, key) }
                }
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                ensureActive()
                state.update { it.copy(screenshotBusy = false, screenshotError = friendly(e)) }
            }
        }
    }

    fun confirm(review: ScreenshotReview) {
        val snapshot = state.value
        val report = snapshot.screenshotReport ?: return
        val task = snapshot.task ?: return
        screenshotJob?.cancel()
        state.update { it.copy(screenshotBusy = true, screenshotError = null) }
        screenshotJob = scope.launch {
            try {
                val updated = images.confirmScreenshot(task, report, review, UUID.randomUUID().toString())
                ensureActive()
                state.update { it.copy(screenshotDialog = false, screenshotBusy = false) }
                analyze(false, 3) { updated }
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                ensureActive()
                if (e is ApiException && e.status == 412) recover(task, report)
                else state.update { it.copy(screenshotBusy = false, screenshotError = friendly(e)) }
            }
        }
    }

    private suspend fun recover(task: Task, report: ScreenshotReport) {
        val current = optional { reads.task(task.id) }?.takeIf { it.id == task.id }
        val latest = optional { images.screenshot(report.assetId, task.id, false) }?.takeIf { it.assetId == report.assetId }
        currentCoroutineContext().ensureActive()
        state.update { it.copy(task = current ?: it.task, screenshotReport = latest ?: it.screenshotReport,
            screenshotBusy = false, screenshotError = "资料版本已更新，请按最新记录重新核对。") }
        if (current != null) analyze(false, 0) { current }
    }

    fun closeScreenshot() {
        screenshotJob?.cancel()
        state.update { it.copy(screenshotDialog = false, screenshotBusy = false) }
    }

    private suspend fun <T> optional(fetch: suspend () -> T): T? = try {
        fetch()
    } catch (e: CancellationException) {
        throw e
    } catch (_: Exception) {
        null
    }
}

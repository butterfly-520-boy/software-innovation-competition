package com.example.digitalselection.ui

import com.example.digitalselection.data.ApiException
import com.example.digitalselection.data.ContractException
import com.example.digitalselection.model.*
import java.io.IOException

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

internal fun AnalysisState.beginAnalysis(reset: Boolean, preferredTab: Int, keepDraft: Boolean) = copy(
    busy = true, preferredResultTab = preferredTab, error = null, choices = emptyList(),
    task = if (reset) null else task, run = if (reset) null else run,
    result = if (reset) null else result, resultIsCurrent = false, restored = !reset && restored,
    observedJdPrices = if (reset) emptyMap() else observedJdPrices,
    triage = null, triageLoading = false, triageError = null,
    audit = null, auditLoading = false, auditError = null,
    videos = null, videosLoading = false, videosError = null,
    prices = null, pricesLoading = false, pricesError = null,
    reviews = null, reviewsLoading = false, reviewsError = null,
    evidenceDialog = false, evidenceLoading = false, evidence = null, evidenceImage = null, evidenceError = null,
    screenshotDialog = keepDraft && screenshotDialog, screenshotBusy = false,
    screenshotReport = screenshotReport.takeIf { keepDraft },
    screenshotError = screenshotError.takeIf { keepDraft },
    screenshotImage = screenshotImage.takeIf { keepDraft },
)

internal fun friendly(error: Exception): String = when {
    error is ApiException && error.status == 412 -> "任务条件已更新，请核查后再修改，或继续查看最新任务。"
    error is ApiException && error.status == 404 -> "任务或证据当前不可用，请检查任务记录或重新提交。"
    error is ApiException -> error.message ?: "接口请求失败"
    error is ContractException || error is IllegalArgumentException -> error.message ?: "接口数据格式不正确"
    error is IOException -> "无法连接后端：请确认 VS Code 后端正在运行，并重新执行 USB 端口映射。"
    else -> "分析暂未完成，请重试。${error.message.orEmpty().take(100)}"
}

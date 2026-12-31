package com.example.digitalselection.ui

import com.example.digitalselection.data.*
import com.example.digitalselection.model.*
import kotlinx.coroutines.*
import kotlinx.coroutines.flow.*
import java.util.UUID

data class AgentState(
    val model: AgentModelInfo? = null,
    val job: AgentJob? = null,
    val loading: Boolean = false,
    val error: String? = null,
    val stopping: Boolean = false,
    val recoveryRequired: Boolean = false,
    val modelChecking: Boolean = false,
    val modelError: String? = null
)

class AgentCoordinator(private val api: AgentApi, private val scope: CoroutineScope,
                       private val onResult: (String, String) -> Unit) {
    private val mutable = MutableStateFlow(AgentState())
    val state = mutable.asStateFlow()
    private var taskId: String? = null
    private var watch: Job? = null
    private var epoch = 0L

    private fun uncertain(expected: Long, message: String) {
        if (epoch == expected) mutable.update {
            it.copy(loading = false, stopping = false, recoveryRequired = true, error = message)
        }
    }

    fun attach(id: String?) {
        if (taskId == id) return
        taskId = id
        watch?.cancel()
        val expected = ++epoch
        // Fence a tap before the restore coroutine even starts.
        mutable.value = AgentState(loading = id != null)
        if (id == null) return
        watch = scope.launch {
            try {
                // A failed model probe must not block restoring a decision.
                val model = try { api.agentModel() }
                    catch (e: CancellationException) { throw e }
                    catch (_: Exception) { null }
                if (epoch != expected) return@launch
                mutable.update { it.copy(model = model) }
                val latest = try { api.agent(id, null) }
                    catch (e: ApiException) { if (e.status == 404) null else throw e }
                if (latest != null) follow(id, latest, expected)
                else if (epoch == expected) mutable.update { it.copy(recoveryRequired = false, error = null) }
            } catch (e: TimeoutCancellationException) {
                uncertain(expected, "等待超时，请重连查看任务是否仍在执行。")
            } catch (e: CancellationException) { throw e }
            catch (e: Exception) { uncertain(expected, e.message ?: "无法确认后台状态，请先重连。") }
            finally { if (epoch == expected) mutable.update { it.copy(loading = false) } }
        }
    }

    fun checkModel() {
        if (state.value.modelChecking) return
        val expected = epoch
        mutable.update { it.copy(modelChecking = true, modelError = null) }
        scope.launch {
            try {
                val model = api.agentModel()
                if (epoch == expected) mutable.update { it.copy(model = model, modelError = null) }
            } catch (e: CancellationException) { throw e }
            catch (_: Exception) { if (epoch == expected) mutable.update {
                it.copy(model = null, modelError = "暂时无法检查模型服务；可尝试规则核对。")
            } }
            finally { if (epoch == expected) mutable.update { it.copy(modelChecking = false) } }
        }
    }

    fun start(result: AnalysisResult, goal: String, quick: Boolean, purchase: Boolean = false,
              confirmedQuotes: List<AgentQuote> = emptyList(), previousJobId: String? = null) {
        if (result.taskId != taskId || !state.value.canSubmit() ||
            goal.isBlank() || goal.length > 300 || (purchase && result.mode != "live")) return
        if (previousJobId != null && (!purchase || state.value.job?.let {
            it.id == previousJobId && it.decisionFor(result) != null } != true)) {
            mutable.update { it.copy(error = "资料或上一轮已变化，请先读取当前结果。") }
            return
        }
        if (confirmedQuotes.isNotEmpty()) {
            val now = java.time.Instant.now()
            if (!purchase || confirmedQuotes.any { quote ->
                    result.alternatives.none(quote::matches) || !freshQuoteAt(quote.observedAt, now)
                }) {
                mutable.update { it.copy(error = "京东报价已失效或商品已变化，请重新核价。") }
                return
            }
        }
        watch?.cancel()
        val expected = ++epoch
        val key = UUID.randomUUID().toString()
        mutable.update { it.copy(loading = true, error = null, job = null, modelChecking = false) }
        watch = scope.launch {
            try {
                val started = when {
                    previousJobId != null -> api.continuePurchase(result.taskId, result.id, goal.trim(), key, previousJobId, confirmedQuotes)
                    confirmedQuotes.isNotEmpty() -> api.startPurchaseAgent(result.taskId, result.id, goal.trim(), key, confirmedQuotes)
                    purchase -> api.startPurchaseAgent(result.taskId, result.id, goal.trim(), key)
                    else -> api.startAgent(result.taskId, result.id, goal, quick, key)
                }
                if (started.baseResultId != result.id || started.mode != (if (purchase) "purchase" else "audit") ||
                    (purchase && (started.previousJobId != previousJobId || started.goal != goal.trim())))
                    throw ContractException("任务版本或模式不匹配，请重新读取。")
                follow(result.taskId, started, expected)
            } catch (e: TimeoutCancellationException) {
                uncertain(expected, "请求或等待超时；可能已提交，请先重连读取记录，不必重复发起。")
            } catch (e: CancellationException) { throw e }
            catch (e: Exception) {
                uncertain(expected, (e.message ?: "请求未确认") + "。请先重连核对后台状态。")
            } finally { if (epoch == expected) mutable.update { it.copy(loading = false) } }
        }
    }

    private suspend fun follow(id: String, first: AgentJob, expected: Long) {
        withTimeout(360_000) {
            var current = first
            while (epoch == expected) {
                if (current.taskId != id || current.id != first.id || current.baseResultId != first.baseResultId ||
                    current.mode != first.mode || current.previousJobId != first.previousJobId)
                    throw ContractException("Agent记录不属于当前任务或上轮需求")
                mutable.update { it.copy(job = current, loading = false, recoveryRequired = false, error = null) }
                if (!current.active) {
                    mutable.update { it.copy(stopping = false) }
                    notifyAnalysis(current)
                    return@withTimeout
                }
                delay(1500)
                current = api.agent(id, first.id)
            }
        }
    }

    private fun notifyAnalysis(job: AgentJob) {
        if (job.resultId != job.baseResultId || (job.usage["analysis_updates"] ?: 0) > 0)
            onResult(job.taskId, job.resultId)
    }

    fun reconnect() {
        val id = taskId ?: return
        if (state.value.stopping) return
        taskId = null
        attach(id)
    }

    fun cancel() {
        val job = state.value.job?.takeIf { it.active && it.taskId == taskId } ?: return
        if (state.value.stopping) return
        val expected = epoch
        mutable.update { it.copy(stopping = true) }
        scope.launch {
            try {
                val stopped = api.cancelAgent(job.taskId, job.id)
                if (stopped.id != job.id || stopped.taskId != job.taskId || stopped.mode != job.mode ||
                    stopped.baseResultId != job.baseResultId || stopped.previousJobId != job.previousJobId || stopped.active)
                    throw ContractException("停止状态未确认")
                if (epoch == expected) {
                    watch?.cancel()
                    ++epoch
                    mutable.update { it.copy(job = stopped, loading = false, stopping = false,
                        recoveryRequired = false, error = null, modelChecking = false) }
                    notifyAnalysis(stopped)
                }
            } catch (e: CancellationException) { throw e }
            catch (_: Exception) {
                // A terminal poll arriving while Cancel was in flight already resolved the request.
                if (epoch == expected && state.value.job?.active == true)
                    uncertain(expected, "停止请求未确认，请重连核对后台状态。")
            } finally { if (epoch == expected) mutable.update { it.copy(stopping = false) } }
        }
    }
}

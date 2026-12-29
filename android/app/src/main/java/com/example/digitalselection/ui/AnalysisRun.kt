package com.example.digitalselection.ui

import com.example.digitalselection.data.ApiException
import com.example.digitalselection.data.ContractException
import com.example.digitalselection.data.TaskReader
import com.example.digitalselection.model.*
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.delay
import kotlinx.coroutines.ensureActive

internal sealed interface RunOutcome {
    data class Completed(val task: Task, val result: AnalysisResult) : RunOutcome
    data class NeedsConfirmation(val task: Task, val products: List<Product>) : RunOutcome
}

/** Follow a single revision and run. All UI publication is left to the coordinator. */
internal class AnalysisRun(private val api: TaskReader) {
    suspend fun await(task: Task, progress: (Run) -> Unit): RunOutcome {
        var run = task.run
        while (true) {
            currentCoroutineContext().ensureActive()
            if (run.taskId != task.id || run.revision != task.revision || run.id != task.run.id)
                throw ContractException("任务版本已变化，旧结果不会覆盖当前页面，请继续查看最新任务")
            progress(run)
            when (run.state) {
                "succeeded" -> {
                    val id = run.resultId ?: throw ContractException("任务完成但缺少结果编号")
                    val latest = finalTask(task)
                    val result = api.result(task.id, id)
                    if (result.id != id || result.taskId != task.id || result.revision != task.revision || result.runId != run.id)
                        throw ContractException("返回结果不属于当前任务版本，已停止展示")
                    return RunOutcome.Completed(latest, result)
                }
                "needs_confirmation" -> {
                    val latest = finalTask(task)
                    val products = run.confirmations.flatMap { it.productIds }.distinct().map { api.product(it) }
                    return RunOutcome.NeedsConfirmation(latest, products)
                }
                "failed" -> throw ApiException(0, "RUN_FAILED", run.issues.joinToString("；").ifBlank { "分析未完成，请重新尝试" })
                "superseded" -> throw ContractException("这个执行批次已被新任务替代，请继续查看最新任务")
            }
            delay(run.pollAfterMs.coerceIn(100L, 5000L))
            run = api.run(run.id)
        }
    }

    private suspend fun finalTask(task: Task): Task {
        if (task.dataMode != "live") return task
        val latest = api.task(task.id)
        currentCoroutineContext().ensureActive()
        if (latest.id != task.id || latest.revision != task.revision || latest.run.id != task.run.id)
            throw ContractException("任务已更新，请继续查看最新版本。")
        return latest
    }
}

/** Row IDs may be reused after edits. Carry prices over by listing/variant, never row position. */
internal fun AnalysisResult.rebindObservations(
    previous: List<Alternative>,
    prices: Map<String, JdObservedPrice>,
    observed: JdObservedPrice?,
): Map<String, JdObservedPrice> {
    val retained = alternatives.mapNotNull { current ->
        val old = previous.singleOrNull { current.sameListing(it) } ?: return@mapNotNull null
        prices[old.id]?.takeIf { acceptsObservation(current, it.title) }?.let { current.id to it }
    }.toMap()
    val added = alternatives.singleOrNull { current -> previous.none { current.sameListing(it) } }
    return if (added != null && observed != null && acceptsObservation(added, observed.title))
        retained + (added.id to observed)
    else retained
}

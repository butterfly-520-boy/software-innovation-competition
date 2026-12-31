package com.example.digitalselection.ui

import com.example.digitalselection.model.AgentJob
import com.example.digitalselection.model.AnalysisResult
import com.example.digitalselection.model.ShoppingIntent

internal val shoppingLabels = mapOf(
    "price" to "价格", "storage" to "存储", "ram" to "运存", "carry" to "轻便",
    "battery" to "续航", "charging" to "充电速度", "cpu_efficiency" to "CPU 能效",
    "gpu_efficiency" to "GPU 能效", "display_refresh" to "厂商最高刷新率",
    "display_sdr" to "SDR 最大亮度", "display_density" to "屏幕标称像素密度",
    "camera_readout" to "4K25p 滚动读出时间", "camera_burst" to "Hi+ 标称最高连拍",
    "memory_bandwidth" to "统一内存标称带宽"
)

/** A relative follow-up is not a full new goal. Only render confirmed intent as explicit constraints. */
internal fun ShoppingIntent.fullGoal(): String? {
    val clauses = buildList {
        budget?.let { add("预算不超过${it}元") }
        minStorage?.let { add("至少${it}GB存储") }
        minRam?.let { add("运存至少${it}GB") }
        maxWeight?.let { add("重量不超过${it}克") }
        priorities.forEachIndexed { index, field ->
            add((if (index == 0) "优先" else "其次") + shoppingLabels.getValue(field))
        }
        excluded.forEach { add("不考虑" + shoppingLabels.getValue(it)) }
    }
    // Never truncate a complete intent to silently lose its final constraint.
    return clauses.joinToString("，").takeIf { it.isNotBlank() && it.length <= 300 }
}

internal fun AgentJob?.confirmedGoalFor(result: AnalysisResult): String? =
    this?.takeIf { it.taskId == result.taskId && it.mode == "purchase" &&
        it.state in setOf("completed","needs_input","budget_exhausted") }
        ?.shopping?.intent?.fullGoal()

internal fun AgentState.canSubmit() = !loading && !stopping && !recoveryRequired && job?.active != true

internal fun jobStatusText(state: String) = when (state) {
    "queued" -> "等待后台执行"
    "running" -> "正在核查"
    "completed" -> "本轮已结束"
    "needs_input" -> "需要补充资料或确认需求"
    "cancelled" -> "已停止"
    "budget_exhausted" -> "已达本轮额度"
    "superseded" -> "分析已变化，旧补查已停止"
    "failed" -> "本轮未完成"
    else -> "状态待确认"
}

internal fun eventStatusText(state: String) = when (state) {
    "completed" -> "已完成"
    "failed" -> "未成功"
    "stopped" -> "已停止"
    else -> "待确认"
}

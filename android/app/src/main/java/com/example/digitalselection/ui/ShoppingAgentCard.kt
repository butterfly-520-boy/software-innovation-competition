package com.example.digitalselection.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.*
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.example.digitalselection.data.IncomingShare
import com.example.digitalselection.model.*
import com.example.digitalselection.ui.theme.WorkspaceAccent
import com.example.digitalselection.ui.theme.workspaceAccent

private val presets = listOf(
    "出差续航" to "经常出差，优先续航，其次轻便",
    "轻装通勤" to "每天通勤，优先轻便，其次充电速度",
    "大容量" to "至少要 256GB 存储，优先价格低，其次续航",
    "GPU 能效" to "优先 GPU 能效，其次续航",
    "CPU 能效" to "优先 CPU 能效，其次充电速度",
    "屏幕刷新率" to "优先厂商标称最高刷新率",
    "录像读出" to "比较4K25p滚动读出时间，不用它代替整体画质",
    "内存带宽" to "优先厂商标称统一内存带宽"
)

private val fields = shoppingLabels

private val statusLabels=mapOf("recommend" to "优先选择","tradeoff" to "各有取舍",
    "no_match" to "暂无匹配","clarify" to "需要确认","insufficient" to "待补资料")
private val constraintNames=mapOf("budget" to "人民币预算上限", "min_storage_gb" to "最低存储",
    "min_ram_gb" to "最低运存", "max_weight_g" to "重量上限","priorities" to "偏好顺序","excluded" to "不计入偏好")

private fun IntentChange.display(value:String?):String {
    if(value==null)return "无条件"
    return when(field) {
        "budget" -> "¥$value"
        "min_storage_gb","min_ram_gb" -> "${value}GB"
        "max_weight_g" -> "${value}g"
        "priorities","excluded" -> value.split(",").joinToString("、") { fields[it] ?: it }
        else -> value
    }
}

private fun ShoppingIntent.constraints() = listOfNotNull(
    budget?.let { "预算 ≤ ¥$it" }, minStorage?.let { "存储 ≥ ${it}GB" },
    minRam?.let { "运存 ≥ ${it}GB" }, maxWeight?.let { "重量 ≤ ${it}g" }
)

/** Mount one route at a time: the single-axis advisor must not run alongside a full decision. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
internal fun ComparisonAssistant(
    result: AnalysisResult, controller: AgentCoordinator, enabled: Boolean,
    onEvidence: (List<EvidenceRef>) -> Unit, onPrice: () -> Unit, onLink: () -> Unit,
    onScreenshot: () -> Unit, onReload: () -> Unit, observations: Map<String,JdObservedPrice>,
    singleMetric: @Composable () -> Unit
) {
    var single by rememberSaveable(result.taskId) { mutableStateOf(false) }
    val state by controller.state.collectAsState()
    val purchasing = state.job?.let { it.taskId == result.taskId && it.mode == "purchase" && it.active } == true
    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            FilterChip(selected = !single || purchasing, onClick = { single = false },
                label = { Text("按需求选购") }, modifier = Modifier.testTag("shopping_mode"))
            FilterChip(selected = single && !purchasing, onClick = { single = true },
                enabled = !purchasing && !state.loading, label = { Text("单项对比") },
                modifier = Modifier.testTag("single_metric_mode"))
        }
        if (single && !purchasing) {
            Text("只看所选指标，不应用选购 Agent 的预算或其他条件。",
                style = MaterialTheme.typography.bodySmall)
            singleMetric()
        } else {
            ShoppingAgentCard(result, controller, enabled, onEvidence, onPrice, onLink, onScreenshot, onReload, observations)
        }
    }
}

@Composable
internal fun AgentLinkDialog(enabled: Boolean, onCancel: () -> Unit, onAppend: (IncomingShare) -> Unit) {
    var text by remember { mutableStateOf("") }
    val share = remember(text) { IncomingShare.parse(text)?.takeIf { it.url != null } }
    AlertDialog(onDismissRequest = onCancel, title = { Text("为当前对比补充资料") },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                OutlinedTextField(text, { text = it.take(4096) }, maxLines = 4,
                    label = { Text("商品、官网或测评链接") },
                    isError = text.isNotBlank() && share == null,
                    modifier = Modifier.fillMaxWidth().testTag("agent_link_text"))
                Text(share?.url ?: "粘贴一条包含 http 或 https 链接的分享内容。",
                    style = MaterialTheme.typography.bodySmall, maxLines = 3)
                Text("资料更新后，请按原需求重新核查。", style = MaterialTheme.typography.bodySmall)
            }
        },
        confirmButton = {
            Button(onClick = { share?.let(onAppend) }, enabled = enabled && share != null,
                modifier = Modifier.testTag("agent_link_append")) { Text("加入当前资料") }
        },
        dismissButton = { TextButton(onCancel) { Text("取消") } })
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
internal fun ShoppingAgentCard(
    result: AnalysisResult, controller: AgentCoordinator, enabled: Boolean,
    onEvidence: (List<EvidenceRef>) -> Unit, onPrice: () -> Unit, onLink: () -> Unit,
    onScreenshot: () -> Unit, onReload: () -> Unit, observations: Map<String,JdObservedPrice>
) {
    val state by controller.state.collectAsState()
    val current = state.job?.takeIf { it.taskId == result.taskId }
    val running = current?.takeIf { it.active }
    val job = current?.takeIf { it.mode == "purchase" }
    val decision = job?.decisionFor(result)?.takeUnless { state.recoveryRequired }
    val validJob = job?.takeIf { it.resultId == result.id || it.baseResultId == result.id }
    val canStart = enabled && state.canSubmit() && running == null
    val colors = MaterialTheme.colorScheme
    val accent = workspaceAccent(WorkspaceAccent.Compare)
    val focus = LocalFocusManager.current
    var draft by rememberSaveable(result.taskId) { mutableStateOf<String?>(null) }
    var editing by rememberSaveable(result.taskId) { mutableStateOf(false) }
    val confirmedGoal = job.confirmedGoalFor(result)
    val goal = draft ?: confirmedGoal ?: job?.takeIf { it.previousJobId == null }?.goal.orEmpty()
    var prompt by remember(result.id, result.runId, result.revision, observations, canStart) {
        mutableStateOf<QuotePrompt?>(null)
    }
    fun submit(text: String, previousJobId: String? = null) {
        if (!canStart || text.isBlank()) return
        focus.clearFocus()
        draft = if (previousJobId == null) text.trim() else null
        editing = false
        val options = result.agentQuoteOptions(observations, java.time.Instant.now())
        if (options.isEmpty()) controller.start(result, text.trim(), quick = false, purchase = true, previousJobId = previousJobId)
        else prompt = QuotePrompt(text.trim(), options, previousJobId)
    }
    prompt?.let { active ->
        AgentQuoteDialog(active, result, onClose = { prompt = null }) { chosen ->
            if (canStart && prompt === active) {
                prompt = null
                controller.start(result, active.goal, quick = false, purchase = true, confirmedQuotes = chosen, previousJobId = active.previousJobId)
            }
        }
    }
    Surface(Modifier.fillMaxWidth().testTag("shopping_agent"), color = colors.surface,
        shape = MaterialTheme.shapes.large) {
        Column(Modifier.background(Brush.linearGradient(listOf(colors.surface, accent.panel.copy(alpha = .48f))))
            .padding(16.dp), verticalArrangement = Arrangement.spacedBy(9.dp)) {
            Text("选购 Agent", Modifier.semantics { heading() }, style = MaterialTheme.typography.titleLarge,
                fontWeight = FontWeight.Bold, color = accent.ink)
            FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                if (running != null) {
                    TextButton(controller::cancel, enabled = !state.stopping,
                        modifier = Modifier.testTag("stop_shopping_agent")) {
                        Text(if (state.stopping) "正在请求停止" else "停止补查")
                    }
                } else if (decision != null) {
                    TextButton({
                        if (!editing) draft = decision.intent.fullGoal().orEmpty()
                        editing = !editing
                    }, modifier = Modifier.testTag("shopping_edit_full_goal")) {
                        Text(if (editing) "返回本轮结论" else "调整完整需求")
                    }
                }
            }
            if (state.loading) LinearProgressIndicator(Modifier.fillMaxWidth())
            if (running != null) {
                Text(if (running.mode == "audit") "正在执行工作台的证据补查" else running.goal,
                    style = MaterialTheme.typography.bodyMedium)
                LinearProgressIndicator(Modifier.fillMaxWidth())
                Text(running.events.lastOrNull()?.message ?: if (running.state == "queued") "等待后台执行" else "正在梳理条件与偏好",
                    style = MaterialTheme.typography.bodySmall,
                    modifier = Modifier.testTag("shopping_progress").semantics { liveRegion = LiveRegionMode.Polite })
            } else if (editing || decision == null) {
                if (job != null && validJob == null) Text("对比资料已变化，旧建议已收起。如需重算，请核对完整需求；旧报价与证据不会复制。",
                    color = colors.tertiary, style = MaterialTheme.typography.bodySmall)
                job?.shopping?.intent?.clarifications?.takeIf { it.isNotEmpty() }?.let { questions ->
                    Text("此前还有条件需要确认。重新提交完整需求时请明确填写这些条件：", style = MaterialTheme.typography.bodySmall)
                    questions.forEach { Text(it, style = MaterialTheme.typography.bodySmall) }
                }
                if (state.recoveryRequired) Text("请求是否已提交尚未确认。请先重连读取后台任务，避免重复发起。",
                    modifier = Modifier.testTag("shopping_recover_required").semantics { liveRegion = LiveRegionMode.Polite },
                    color = colors.error, style = MaterialTheme.typography.bodyMedium)
                OutlinedTextField(goal, { draft = it.take(300) }, enabled = !state.loading && !state.recoveryRequired,
                    modifier = Modifier.fillMaxWidth().testTag("shopping_goal"), maxLines = 5,
                    shape = RoundedCornerShape(16.dp), label = { Text("完整选购需求") },
                    supportingText = { Text("${goal.length}/300 字；仅填写本轮确认的条件") },
                    placeholder = { Text("例如：预算六千，256GB 起，常出差优先续航") })
                Button({ submit(goal) }, enabled = canStart && goal.isNotBlank() && goal.length<=300,
                    shape = MaterialTheme.shapes.medium,
                    modifier = Modifier.fillMaxWidth().testTag("start_shopping_agent")) {
                    Text(if (state.model?.ready == false) "按规则核对候选" else "比较并补查缺项")
                }
                Text("常用目标（提交完整需求）", style = MaterialTheme.typography.labelLarge)
                FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(3.dp)) {
                    presets.forEachIndexed { index, (label, text) ->
                        SuggestionChip(onClick = { submit(text) }, label = { Text(label) }, enabled = canStart,
                            modifier = Modifier.testTag("shopping_preset_$index"))
                    }
                }
                Text(when (state.model?.ready) {
                    false -> "模型未就绪：可核对明确条件，未确认的使用场景需要澄清。"
                    true -> "预设将提交完整需求。补查可能联网并更新本次分析。"
                    null -> "模型状态暂未确认；明确条件可按规则核对，具体场景必要时会请你确认。"
                }, style = MaterialTheme.typography.bodySmall, color = colors.onSurfaceVariant)
            }
            if (job != null && decision != null && !editing) {
                Text(job.goal, color = colors.onSurfaceVariant, style = MaterialTheme.typography.bodySmall)
                if (decision.intent.budget != null || "price" in decision.intent.priorities) {
                    Text("分析于 ${localTimestamp(job.updatedAt)} · 价格为采集时记录",
                        style = MaterialTheme.typography.labelSmall, color = colors.onSurfaceVariant)
                }
                Text(decision.summary, fontWeight = FontWeight.Bold, style = MaterialTheme.typography.titleMedium,
                    modifier = Modifier.testTag("shopping_summary").semantics { heading(); liveRegion = LiveRegionMode.Polite })
                job.continuation?.let { change ->
                    Text("上轮 ${statusLabels[change.previousStatus]} → 本轮 ${statusLabels[change.currentStatus]}",
                        color = colors.primary, style=MaterialTheme.typography.labelLarge,
                        modifier=Modifier.testTag("shopping_turn_transition"))
                    if (change.clarificationPending) Text("仍有待确认条件，未把不明确的提案当成事实。",
                        style=MaterialTheme.typography.bodySmall, color=colors.tertiary)
                    else if(change.changes.isEmpty()) Text("沿用已确认需求，按当前资料重新核对。", style=MaterialTheme.typography.bodySmall)
                    change.changes.forEach { item ->
                        Text("${constraintNames.getValue(item.field)}：${item.display(item.before)} → ${item.display(item.after)}",
                            style=MaterialTheme.typography.bodySmall)
                    }
                    Text("前一轮页面价与证据引用不会复制到本轮。", style=MaterialTheme.typography.labelSmall)
                }
                Text("先看本轮结论，再按需核对条件、来源或修改需求。", style = MaterialTheme.typography.bodySmall)
                var followUp by rememberSaveable(job.id) { mutableStateOf("") }
                OutlinedTextField(followUp, { followUp = it.take(300) }, enabled = canStart,
                    label = { Text(if (decision.status == "clarify") "回答待确认条件" else "继续上一轮") },
                    placeholder = { Text(if (decision.status == "clarify") "写明确的修改，例如预算3000元" else "例如：预算再加500元，其他不变") },
                    maxLines = 4, modifier = Modifier.fillMaxWidth().testTag("shopping_next_turn"))
                Button({ submit(followUp, job.id) }, enabled = canStart && followUp.isNotBlank(),
                    shape = MaterialTheme.shapes.medium,
                    modifier = Modifier.fillMaxWidth().testTag("shopping_continue")) {
                    Text(if (decision.status=="clarify") "确认条件并重新比较" else "沿用条件并重新比较")
                }
                if (decision.status != "clarify") {
                    TextButton({ submit("按原需求重新核查", job.id) }, enabled = canStart,
                        modifier = Modifier.testTag("repeat_shopping_goal")) {
                        Text("按原需求重新核查")
                    }
                }
                DecisionContent(decision, result, onEvidence, onPrice, onLink, onScreenshot, enabled = enabled && !state.recoveryRequired)
            } else if (validJob != null && !validJob.active && !editing) {
                val needsReload = validJob.resultId != result.id ||
                    (validJob.shopping != null && validJob.state in setOf("completed","needs_input","budget_exhausted"))
                Text(if (needsReload) "结果或引用已变化，读取对应版本后再查看建议。"
                    else validJob.reason ?: "本轮没有可展示的建议。", color = colors.tertiary,
                    style = MaterialTheme.typography.bodyMedium)
                if (needsReload) TextButton(onReload, enabled = enabled) { Text("读取当前对比") }
            }
            if (validJob != null && !editing && validJob.events.isNotEmpty()) {
                var log by rememberSaveable(validJob.id) { mutableStateOf(false) }
                TextButton({ log = !log }, contentPadding = PaddingValues(0.dp), modifier = Modifier.testTag("shopping_steps")) {
                    Text(if (log) "收起过程" else "查看过程 · ${validJob.events.size} 步 · 查询 ${validJob.usage["source_reads"] ?: 0} 次")
                }
                if (log) validJob.events.forEach { event ->
                    Text("${event.sequence} · ${eventStatusText(event.status)}：${event.message}", style = MaterialTheme.typography.bodySmall)
                }
            }
            state.error?.let {
                Text(it, color = colors.error, style = MaterialTheme.typography.bodySmall,
                    modifier = Modifier.semantics { liveRegion = LiveRegionMode.Polite })
                TextButton(controller::reconnect, enabled = !state.stopping,
                    modifier = Modifier.testTag("shopping_reconnect")) { Text("重新连接并读取记录") }
            }
            state.modelError?.let { Text(it, style = MaterialTheme.typography.bodySmall, color = colors.onSurfaceVariant) }
            Text("预算默认按公开标价核对。有匹配的京东页面价时，可逐条确认后用于本次分析。",
                style = MaterialTheme.typography.labelSmall, color = colors.onSurfaceVariant)
        }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun DecisionContent(
    decision: ShoppingDecision, result: AnalysisResult, onEvidence: (List<EvidenceRef>) -> Unit,
    onPrice: () -> Unit, onLink: () -> Unit, onScreenshot: () -> Unit, enabled: Boolean
) {
    val colors = MaterialTheme.colorScheme
    val intent = decision.intent
    val mode = if (intent.interpretation == "model_assisted") "模型辅助理解" else "规则解析"
    val status = when (decision.status) {
        "recommend" -> "优先选择"
        "tradeoff" -> "各有取舍"
        "no_match" -> "暂无匹配"
        "clarify" -> "需要确认"
        else -> "待补资料"
    }
    Text("$status · $mode", style = MaterialTheme.typography.labelLarge, color = colors.primary,
        modifier = Modifier.testTag("shopping_decision_status").semantics { stateDescription = status })
    val constraints = intent.constraints()
    if (constraints.isNotEmpty()) FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp),
        verticalArrangement = Arrangement.spacedBy(5.dp)) {
        constraints.forEach { label ->
            Surface(shape = MaterialTheme.shapes.small, color = colors.primaryContainer) {
                Text(label, Modifier.padding(horizontal = 9.dp,vertical = 5.dp), style = MaterialTheme.typography.labelMedium)
            }
        }
    }
    if (intent.priorities.isNotEmpty()) Text("偏好顺序  " + intent.priorities.joinToString("  ›  ") { fields.getValue(it) },
        style = MaterialTheme.typography.labelLarge)
    if (intent.excluded.isNotEmpty()) Text("不计入偏好  " + intent.excluded.joinToString("、") { fields.getValue(it) },
        style = MaterialTheme.typography.bodySmall)
    intent.clarifications.filterNot { it == decision.summary }.forEach {
        Text(it, color = colors.tertiary, style = MaterialTheme.typography.bodyMedium)
    }
    if (decision.tradeoff.isNotBlank()) Text(decision.tradeoff, style = MaterialTheme.typography.bodyMedium)
    if (decision.explanationRefs.isNotEmpty()) {
        TextButton({ onEvidence(decision.explanationRefs) }, modifier=Modifier.testTag("shopping_explanation_evidence")) {
            Text(if (decision.explanationSource == "model_selected") "核对模型选择的本轮解释依据" else "核对本轮解释依据")
        }
    }
    val remaining = decision.gaps
    if (decision.followUp.isNotBlank()) Text(decision.followUp, color = colors.onSurfaceVariant,
        style = MaterialTheme.typography.bodyMedium, modifier = Modifier.testTag("shopping_follow_up"))
    if (remaining.isNotEmpty()) {
        var all by rememberSaveable(decision) { mutableStateOf(false) }
        Text("还需核对 · ${remaining.size} 项", style = MaterialTheme.typography.labelLarge, color = colors.tertiary)
        (if (all) remaining else remaining.take(2)).forEach { gap ->
            Text(gap.message, style = MaterialTheme.typography.bodySmall)
        }
        if (remaining.size > 2) TextButton({ all = !all }) { Text(if (all) "收起缺项" else "其余 ${remaining.size-2} 项") }
        FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            if (remaining.any { it.action == "price" }) OutlinedButton(onPrice, enabled = enabled) { Text("核对报价") }
            OutlinedButton(onScreenshot, enabled = enabled) { Text("补充截图") }
            OutlinedButton(onLink, enabled = enabled) { Text("补充链接") }
        }
    }
    decision.rows.forEach { row ->
        var open by rememberSaveable(row.alternativeId,decision.resultId) { mutableStateOf(false) }
        val (state, ink) = when (row.state) {
            "eligible" -> "符合" to colors.secondary
            "excluded" -> "未满足" to colors.tertiary
            else -> "待核" to colors.primary
        }
        Surface(color = colors.surface, shape = MaterialTheme.shapes.medium) {
            Column(Modifier.fillMaxWidth().padding(horizontal = 12.dp, vertical = 6.dp),
                verticalArrangement = Arrangement.spacedBy(4.dp)) {
                Surface(onClick = { open = !open }, color = colors.surfaceContainer,
                    shape = MaterialTheme.shapes.small,
                    modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp)
                        .testTag("shopping_row_${row.alternativeId}").semantics {
                            stateDescription = if (open) "$state，已展开" else "$state，已收起"
                        }) {
                    Column(Modifier.fillMaxWidth().padding(10.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                        Text(result.label(row.alternativeId), color = colors.onSurface, fontWeight = FontWeight.Bold)
                        Text("$state · ${if (open) "收起依据" else "展开依据"}", color = ink)
                    }
                }
                (if (open) row.reasons else row.reasons.take(1)).forEach { Text(it, style = MaterialTheme.typography.bodySmall) }
                row.jdQuote?.let { AgentQuoteResult(it, onPrice) }
                if (open) row.facts.forEachIndexed { index, fact ->
                    HorizontalDivider()
                    Surface(onClick = { onEvidence(fact.refs) }, color = colors.surfaceContainerLow,
                        shape = MaterialTheme.shapes.small,
                        modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp)
                            .testTag("shopping_fact_${row.alternativeId}_$index")) {
                        Column(Modifier.fillMaxWidth().padding(10.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                            Text("${fields.getValue(fact.field)} · ${fact.display}", color = colors.onSurface)
                            Text("核查 ${fact.refs.size} 条依据 ›")
                        }
                    }
                }
                if (open && row.facts.isEmpty() && row.jdQuote == null) Text("该项暂无可回查的数值。", style = MaterialTheme.typography.bodySmall)
            }
        }
    }
}

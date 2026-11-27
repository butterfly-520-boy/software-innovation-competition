package com.example.digitalselection.ui

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.ui.graphics.Brush
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import kotlinx.coroutines.CancellationException
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.example.digitalselection.model.*

internal enum class BuyingPriority(val label: String, val metricIds: Set<String>, val preferLarger: Boolean) {
    Battery("续航", setOf("battery_runtime_socpk_5", "battery_runtime_audio"), true),
    Carry("轻便", setOf("carry_weight"), false),
    Charging("充电", setOf("charging_duration_full"), false)
}

internal data class BuyingFinding(val headline: String, val detail: String, val refs: List<EvidenceRef>)

internal fun buyingFinding(result: AnalysisResult, audit: EvidenceAuditReport?, priority: BuyingPriority): BuyingFinding {
    val comparable = audit?.takeIf { it.resultId == result.id }?.groups.orEmpty()
        .filter { it.status == "comparable" && it.missing.isEmpty() }
        .map { group -> group.records.map { it.ref }.toSet() }
    val blocks = result.blocks.filterIsInstance<ResultBlock.Metric>().filter { it.metricId in priority.metricIds }
    val options = blocks.mapNotNull { block ->
        val values = block.data.mapNotNull { datum ->
            val amount = datum.value.numeric()?.takeIf(Double::isFinite) ?: return@mapNotNull null
            (datum to amount).takeIf { datum.basis.refs.isNotEmpty() }
        }.distinctBy { it.first.alternativeId }
        val refs = values.flatMap { it.first.basis.refs }.distinct()
        if (values.size != result.alternatives.size || values.size < 2 ||
            (block.comparable != "comparable" && comparable.none { it.containsAll(refs) })) return@mapNotNull null
        values.sortedBy { if (priority.preferLarger) -it.second else it.second } to block.title
    }
    if (options.isEmpty()) {
        val single = result.alternatives.singleOrNull()
        val sourced = if (single == null) emptyList() else blocks.mapNotNull { block ->
            val value = block.data.singleOrNull { datum ->
                datum.alternativeId == single.id && datum.value.numeric()?.isFinite() == true && datum.basis.refs.isNotEmpty()
            }
            value?.let { block.title to it }
        }
        if (single != null && sourced.size == 1) {
            val (measurement, datum) = sourced.single()
            return BuyingFinding("可把 ${single.label} 留在候选",
                "$measurement 为 ${datum.value.display()}。建议先核对你选的版本和当前网页报价。", datum.basis.refs)
        }
        return BuyingFinding(if (single == null) "暂时无法判断哪款更合适" else "先核对 ${single.label}",
            "关注${priority.label}时，优先确认同条件实测及当前报价。", emptyList())
    }
    val winners = options.map { (values, _) -> values.takeWhile { it.second == values.first().second }.map { it.first.alternativeId } }
    val optionsAgree = winners.all { it.size == 1 && it == winners.first() }
    if (!optionsAgree) return BuyingFinding("目前看不出稳定优势", "同口径结果并列，或不同实验结果的排序不一致。",
        options.flatMap { (values, _) -> values.flatMap { it.first.basis.refs } }.distinct())
    val (values, context) = options.first()
    val best = values.first().first
    val second = values[1].first
    return BuyingFinding("优先考虑 ${result.label(best.alternativeId)}",
        "$context · ${best.value.display()} vs ${second.value.display()}。其他维度和成交条件需单独核对。",
        values.flatMap { it.first.basis.refs }.distinct())
}

@Composable
internal fun BuyingAdvice(
    result: AnalysisResult, state: AnalysisState, controller: AnalysisCoordinator, showEvidence: (List<EvidenceRef>) -> Unit,
    onAssistant: () -> Unit
) {
    var priority by rememberSaveable(result.taskId) { mutableStateOf(BuyingPriority.Battery.name) }
    val selected = BuyingPriority.valueOf(priority)
    val finding = remember(result, state.audit, selected) { buyingFinding(result, state.audit, selected) }
    var advice by remember(result.id, selected) { mutableStateOf<AgentPurchaseAdvice?>(null) }
    var attempt by remember(result.id, selected) { mutableIntStateOf(0) }
    var loadingReason by remember(result.id, selected) { mutableStateOf(false) }
    var reasonError by remember(result.id, selected) { mutableStateOf(false) }
    LaunchedEffect(result.id, selected, attempt, state.resultIsCurrent) {
        if (attempt == 0 || !state.resultIsCurrent) return@LaunchedEffect
        loadingReason = true
        reasonError = false
        advice = null
        try { advice = controller.loadPurchaseAdvice(result, selected.name.lowercase()) }
        catch (cancelled: CancellationException) { throw cancelled }
        catch (_: Exception) { reasonError = true }
        finally { loadingReason = false }
    }
    val agent by controller.agent.state.collectAsState()
    val job = agent.job?.takeIf { it.taskId == result.taskId && result.id in setOf(it.baseResultId, it.resultId) }
    Surface(modifier = Modifier.fillMaxWidth().testTag("buying_advice"), shape = RoundedCornerShape(24.dp),
        color = MaterialTheme.colorScheme.primaryContainer, contentColor = MaterialTheme.colorScheme.onPrimaryContainer) {
        Column(Modifier.background(Brush.linearGradient(listOf(MaterialTheme.colorScheme.primaryContainer,
            MaterialTheme.colorScheme.surface, MaterialTheme.colorScheme.secondaryContainer))).padding(18.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Text("Agent 购买建议", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold)
            Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                BuyingPriority.entries.forEach {
                    FilterChip(selected = selected == it, onClick = { priority = it.name }, label = { Text(it.label) })
                }
            }
            Button(onClick = { attempt++ }, enabled = !loadingReason && state.resultIsCurrent,
                modifier = Modifier.testTag("generate_purchase_reason")) {
                Text(if (loadingReason) "Agent 正在选择证据…" else "生成推荐理由")
            }
            if (loadingReason) LinearProgressIndicator(Modifier.fillMaxWidth())
            val reason = advice?.reason
            if (reason != null) {
                Text(reason.title, style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold)
                Text(reason.detail, style = MaterialTheme.typography.bodyMedium)
                Text(reason.caveat, color = MaterialTheme.colorScheme.onSurfaceVariant, style = MaterialTheme.typography.bodySmall)
                TextButton(onClick = { showEvidence(reason.refs) }, modifier = Modifier.testTag("agent_reason_evidence")) { Text("查看 Agent 引用的证据") }
            } else {
                advice?.message?.takeIf(String::isNotBlank)?.let { Text(it, style = MaterialTheme.typography.bodySmall) }
                if (reasonError) Text("本轮未能取得推荐理由，可以重试。", style = MaterialTheme.typography.bodySmall)
                Text("现有证据摘要", style = MaterialTheme.typography.labelMedium)
                Text(finding.headline, style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold)
                Text(finding.detail, style = MaterialTheme.typography.bodyMedium)
                if (finding.refs.isNotEmpty()) TextButton(onClick = { showEvidence(finding.refs) }) { Text("查看依据") }
            }
            HorizontalDivider(color = MaterialTheme.colorScheme.primary.copy(alpha = .2f))
            if (job?.active == true) {
                LinearProgressIndicator(Modifier.fillMaxWidth())
                Text("Agent 正在补查资料")
                TextButton(onClick = onAssistant) { Text("查看进度") }
            } else {
                Button(onClick = {
                    controller.agent.start(result, "为当前商品补查${selected.label}与报价，只采用有来源且条件可比的记录，再更新购买建议。", true)
                }, enabled = agent.model?.ready == true && !agent.loading && state.resultIsCurrent,
                    modifier = Modifier.testTag("agent_buying_check")) { Text("Agent 补查资料") }
                if (agent.model?.ready != true) Text("本地模型服务暂未就绪，当前建议来自已有证据。", style = MaterialTheme.typography.bodySmall)
                if (job != null) TextButton(onClick = onAssistant) { Text("查看核查记录") }
            }
            state.triage?.takeIf { it.resultId == result.id && it.items.isNotEmpty() }?.let { report ->
                Text("模型标记 ${report.items.count { it.priority != "routine" }} 对优先核查记录",
                    style = MaterialTheme.typography.labelMedium)
            }
        }
    }
}

/** Each column is a product, each colored marker is an audited evidence group. */
@Composable
internal fun EvidenceFingerprint(result: AnalysisResult, audit: EvidenceAuditReport, onOpen: (List<EvidenceRef>) -> Unit) {
    val groups = audit.groups.take(8)
    if (groups.isEmpty()) return
    val scheme = MaterialTheme.colorScheme
    Card(Modifier.fillMaxWidth().testTag("evidence_fingerprint")) {
        Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(7.dp)) {
            Text("证据地图", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold)
            Text("实心点可比，空心点待核，无点缺少记录", style = MaterialTheme.typography.bodySmall)
            Row {
                Spacer(Modifier.width(112.dp))
                result.alternatives.forEachIndexed { index, alternative ->
                    Text("${index+1}", Modifier.weight(1f), color = scheme.primary)
                }
            }
            groups.forEach { group ->
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text(group.title, Modifier.width(112.dp), maxLines = 2, style = MaterialTheme.typography.labelSmall)
                    result.alternatives.forEach { alternative ->
                        val records = group.records.filter { it.alternativeId == alternative.id }.map { it.ref }
                        TextButton(onClick = { onOpen(records) }, enabled = records.isNotEmpty(), modifier = Modifier.weight(1f),
                            contentPadding = PaddingValues(0.dp)) {
                            val mark = if (records.isEmpty()) "—" else if (group.status == "comparable") "●" else "○"
                            Text(mark, color = if (records.isEmpty()) scheme.outline else scheme.primary)
                        }
                    }
                }
            }
            result.alternatives.forEachIndexed { index, alternative ->
                Text("${index+1}  ${alternative.label}", maxLines = 1, style = MaterialTheme.typography.labelSmall)
            }
        }
    }
}

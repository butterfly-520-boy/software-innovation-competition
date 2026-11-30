package com.example.digitalselection.ui

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.snapshots.SnapshotStateMap
import kotlinx.coroutines.CancellationException
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.selected
import androidx.compose.ui.semantics.semantics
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


@OptIn(ExperimentalLayoutApi::class)
@Composable
internal fun BuyingAdvice(
    result: AnalysisResult, state: AnalysisState, controller: AnalysisCoordinator,
    summaries: SnapshotStateMap<BuyingPriority, AgentPurchaseAdvice>,
    showEvidence: (List<EvidenceRef>) -> Unit, onAssistant: () -> Unit,
) {
    var priority by rememberSaveable(result.taskId) { mutableStateOf(BuyingPriority.Battery.name) }
    val selected = BuyingPriority.valueOf(priority)
    val live = state.dataMode == "live"
    val advice = summaries[selected]
    val finding = remember(result, state.audit, selected) { buyingFinding(result, state.audit, selected) }
    var attempt by remember(result.id, selected) { mutableIntStateOf(0) }
    var loading by remember(result.id, selected) { mutableStateOf(false) }
    var retry by remember(result.id, selected) { mutableStateOf(false) }
    LaunchedEffect(result.id, selected, attempt, live, state.resultIsCurrent) {
        if (!live || !state.resultIsCurrent || selected in summaries) return@LaunchedEffect
        loading = true
        retry = false
        try {
            summaries[selected] = controller.loadPurchaseAdvice(result, selected.name.lowercase())
        } catch (cancelled: CancellationException) {
            throw cancelled
        } catch (_: Exception) {
            retry = true
        } finally {
            loading = false
        }
    }

    val agent by controller.agent.state.collectAsState()
    val job = agent.job?.takeIf { it.taskId == result.taskId && result.id in setOf(it.baseResultId, it.resultId) }
    val theme = MaterialTheme.colorScheme
    val reason = advice?.reason

    val dimensions = advice?.dimensions.orEmpty()
    Column(Modifier.fillMaxWidth().testTag("buying_advice"), verticalArrangement = Arrangement.spacedBy(14.dp)) {
        Column(verticalArrangement = Arrangement.spacedBy(5.dp)) {
            Text("按你的优先项选", style = MaterialTheme.typography.headlineSmall, fontWeight = FontWeight.Bold)
            Text(result.alternatives.joinToString("  /  ") { it.label },
                style = MaterialTheme.typography.bodySmall, color = theme.onSurfaceVariant,
                maxLines = 2, overflow = androidx.compose.ui.text.style.TextOverflow.Ellipsis)
        }
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            BuyingPriority.entries.forEach { choice ->
                val checked = selected == choice
                Surface(
                    onClick = { priority = choice.name },
                    modifier = Modifier.weight(1f).semantics { this.selected = checked },
                    color = if (checked) theme.primary else theme.surface,
                    contentColor = if (checked) theme.onPrimary else theme.onSurfaceVariant,
                    shape = RoundedCornerShape(10.dp),
                    border = if (checked) null else BorderStroke(1.dp, theme.outlineVariant),
                ) {
                    Box(Modifier.heightIn(min = 46.dp).padding(horizontal = 6.dp, vertical = 9.dp),
                        contentAlignment = Alignment.Center) {
                        Text(choice.label, style = MaterialTheme.typography.labelLarge, fontWeight = FontWeight.SemiBold)
                    }
                }
            }
        }

        if (loading) {
            LinearProgressIndicator(Modifier.fillMaxWidth())
            Text("正在核对${selected.label}证据", style = MaterialTheme.typography.bodyMedium)
        } else {
            val ranked = reason?.kind == "recommend"
            val generated = !reason?.narrative.isNullOrBlank()
            val title = when {
                reason != null -> reason.title
                !live -> finding.headline
                advice?.status == "model_unavailable" || retry -> "本次建议未生成"
                dimensions.isNotEmpty() -> "${selected.label}各项需要权衡"
                else -> "${selected.label}暂缺可比证据"
            }
            val description = when {
                generated -> reason!!.narrative.orEmpty()
                reason != null -> if (advice?.nextCheck == null) "${reason.detail} ${reason.caveat}" else reason.detail
                !live -> finding.detail
                retry -> "连接资料服务后再试。"
                else -> advice?.message.orEmpty()
            }
            Surface(
                modifier = Modifier.fillMaxWidth(),
                shape = RoundedCornerShape(12.dp),
                color = if (ranked) theme.primaryContainer else theme.surface,
                contentColor = if (ranked) theme.onPrimaryContainer else theme.onSurface,
                border = if (ranked) null else BorderStroke(1.dp, theme.outlineVariant),
            ) {
                Row(Modifier.height(IntrinsicSize.Min)) {
                    Box(Modifier.width(4.dp).fillMaxHeight().background(if (ranked) theme.primary else theme.tertiary))
                    Column(Modifier.weight(1f).padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                        Text(
                            when {
                                !live -> "${selected.label}选购预览"
                                generated -> "AI 购买理由 · ${selected.label}"
                                reason != null -> "证据结论 · ${selected.label}"
                                else -> "${selected.label}判断"
                            }, style = MaterialTheme.typography.labelMedium,
                            color = if (ranked) theme.primary else theme.onSurfaceVariant, fontWeight = FontWeight.Bold,
                        )
                        Text(title, style = MaterialTheme.typography.headlineSmall, fontWeight = FontWeight.Bold)
                        if (description.isNotBlank()) Text(description, style = MaterialTheme.typography.bodyLarge,
                            modifier = Modifier.testTag("purchase_rationale"))
                        if (reason != null) {
                            TextButton(onClick = { showEvidence(reason.refs) }, contentPadding = PaddingValues(0.dp),
                                modifier = Modifier.testTag("agent_reason_evidence")) {
                                Text(if (ranked) "核对推荐依据 · ${reason.refs.size} 条"
                                    else "查看${selected.label}记录 · ${reason.refs.size} 条")
                            }
                        }
                    }
                }
            }
        }

        if (dimensions.isNotEmpty()) {
            PurchaseComparison(dimensions, reason?.dimensionId, result.alternatives, showEvidence, selected.label)
        } else if (!loading && live && advice?.status != "model_unavailable" && !retry) {
            Text("${selected.label}暂无同口径的对照图", style = MaterialTheme.typography.bodySmall,
                modifier = Modifier.testTag("purchase_focus_empty"), color = theme.onSurfaceVariant)
        }

        advice?.nextCheck?.let { check ->
            Column(verticalArrangement = Arrangement.spacedBy(5.dp)) {
                HorizontalDivider(color = theme.outlineVariant)
                Text(if (check.source == "classifier") "模型建议优先核查" else "下单前先核对",
                    style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.Bold)
                Text(check.message, style = MaterialTheme.typography.bodyMedium, color = theme.onSurfaceVariant)
                if (check.refs.isNotEmpty()) TextButton(onClick = { showEvidence(check.refs) }) {
                    Text("查看待核查记录")
                }
            }
        }
        advice?.tradeoff?.let { axis ->
            val winner = axis.points.firstOrNull { it.alternativeId == axis.winnerId }
            if (winner != null) {
                var expanded by remember(axis.id, selected) { mutableStateOf(false) }
                TextButton(onClick = { expanded = !expanded }) {
                    Text(if (expanded) "收起其他指标" else "另看其他指标的取舍")
                }
                if (expanded) {
                    Text("如果你更在意${axis.metric.substringAfterLast(" · ")}，${winner.label} 在这一项更合适。",
                        style = MaterialTheme.typography.bodyMedium)
                    TextButton(onClick = { showEvidence(axis.points.map { it.ref }) }) { Text("查看这一项的证据") }
                }
            }
        }
        if (job?.active == true) {
            LinearProgressIndicator(Modifier.fillMaxWidth())
            TextButton(onClick = onAssistant) { Text("查看补查进度") }
        } else if (live && !loading) {
            FlowRow(horizontalArrangement = Arrangement.spacedBy(7.dp)) {
                if (reason?.kind != "recommend" || advice?.nextCheck != null || job != null) {
                    OutlinedButton(onClick = {
                        controller.agent.start(result,
                            "为当前商品补查${selected.label}的同口径证据；优先核对影响购买判断的测试条件。", true)
                    }, enabled = agent.model?.ready == true && !agent.loading && state.resultIsCurrent,
                        modifier = Modifier.testTag("agent_buying_check")) { Text("让 Agent 补查${selected.label}") }
                }
                if (retry || advice?.status == "model_unavailable" ||
                    (reason?.kind == "recommend" && reason.narrative == null)) {
                    TextButton(onClick = { summaries.remove(selected); attempt++ },
                        modifier = Modifier.testTag("generate_purchase_reason")) { Text("重新生成购买理由") }
                }
                if (job != null) TextButton(onClick = onAssistant) { Text("核查记录") }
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
            Text("● 可比   ◐ 仅参考   ! 有冲突   — 无数据",
                style = MaterialTheme.typography.bodySmall, color = scheme.onSurfaceVariant)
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
                            val (mark, color) = when {
                                records.isEmpty() -> "—" to scheme.outline
                                group.status == "comparable" -> "●" to scheme.secondary
                                group.status == "conflict" -> "!" to scheme.error
                                else -> "◐" to scheme.tertiary
                            }
                            Text(mark, color = color, fontWeight = FontWeight.Bold)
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

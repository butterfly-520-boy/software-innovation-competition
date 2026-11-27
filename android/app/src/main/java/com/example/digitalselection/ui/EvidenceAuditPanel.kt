package com.example.digitalselection.ui

import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.unit.dp
import com.example.digitalselection.model.*

@Composable
fun EvidenceAuditPanel(state: AnalysisState,onEvidence:(List<EvidenceRef>)->Unit,onRefresh:()->Unit,onScreenshot:()->Unit,onLink:()->Unit) {
    val result=state.result ?: return
    Column(verticalArrangement=Arrangement.spacedBy(14.dp),modifier=Modifier.testTag("evidence_audit_panel")) {
        Text("核对与资料缺口",style=MaterialTheme.typography.titleLarge)
        if(state.auditLoading) LinearProgressIndicator(Modifier.fillMaxWidth())
        state.auditError?.let { Text(it,color=MaterialTheme.colorScheme.tertiary) }
        if(!state.resultIsCurrent) { Text("等待当前版本完成后更新核对记录。");return@Column }
        state.audit?.let { report ->
            Text("可比较 ${report.counts["comparable"] ?: 0} · 仅参考 ${report.counts["reference_only"] ?: 0} · 冲突 ${report.counts["conflict"] ?: 0} · 有缺口 ${report.counts["missing"] ?: 0}")
            report.groups.forEach { group ->
                Card(Modifier.fillMaxWidth()) { Column(Modifier.padding(16.dp),verticalArrangement=Arrangement.spacedBy(8.dp)) {
                    Text(group.title,style=MaterialTheme.typography.titleMedium)
                    Text(when(group.status) { "comparable"->"可按标注范围比较";"conflict"->"同口径数值存在冲突";"missing"->"部分商品缺少这一口径";else->"保留记录，暂作参考" },color=MaterialTheme.colorScheme.primary)
                    group.reasons.forEach { Text(it,style=MaterialTheme.typography.bodySmall) }
                    group.context.forEach { Text(it,style=MaterialTheme.typography.labelSmall) }
                    group.records.forEach { record ->
                        TextButton(onClick={onEvidence(listOf(record.ref))}) { Text("${result.label(record.alternativeId)} · ${record.display}"+(if(record.converted) "（已换算单位）" else "")) }
                    }
                    if(group.missing.isNotEmpty()) Text("待补充："+group.missing.joinToString { result.label(it) },style=MaterialTheme.typography.bodySmall)
                } }
            }
            Text("补充资料建议",style=MaterialTheme.typography.titleMedium)
            report.actions.forEach { action ->
                Text(action.message,style=MaterialTheme.typography.bodySmall)
                OutlinedButton(onClick={when(action.kind){"add_screenshot"->onScreenshot();"refresh_sources"->onRefresh();else->onLink()}},enabled=!state.busy) {
                    Text(when(action.kind){"add_screenshot"->"补充报价截图";"refresh_sources"->"重新读取来源";else->"补充测评链接"})
                }
            }
            Text("核对记录对应当前结果版本。补充资料由你确认后执行。",style=MaterialTheme.typography.bodySmall)
        }
        if(state.auditError!=null) TextButton(onClick=onRefresh,enabled=!state.busy){Text("刷新分析生成核对记录")}
    }
}

@Composable
internal fun ModelTriageCard(
    result: AnalysisResult,
    state: AnalysisState,
    loadTriage: () -> Unit,
    onEvidence: (List<EvidenceRef>) -> Unit
) {
    val report = state.triage?.takeIf { it.resultId == result.id }
    val busy = state.triageLoading
    val error = state.triageError
    var expanded by remember(result.id) { mutableStateOf(false) }
    OutlinedCard(Modifier.fillMaxWidth().testTag("triage_card")) {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Text("辅助核查", style = MaterialTheme.typography.titleMedium)
            Text("实验模型帮助排列核查顺序。比较口径请以证据核对为准。", style = MaterialTheme.typography.bodySmall)
            if (report == null) {
                OutlinedButton(enabled = !busy, modifier = Modifier.testTag("triage_load"), onClick = loadTriage) { Text(if (busy) "正在核查…" else if (error != null) "重试辅助核查" else "查看优先核查项") }
            }
            error?.let { Text(it, style = MaterialTheme.typography.bodySmall) }
            report?.let { value ->
                Text("优先核查项 · ${value.items.size} 对", modifier = Modifier.testTag("triage_results"))
                if (value.items.isEmpty()) Text("当前结果没有可供辅助核查的成对证据。")
                val visible = if (expanded) value.items else value.items.take(3)
                visible.forEachIndexed { index, pair ->
                    HorizontalDivider()
                    val metric = when (pair.metric) {
                        "carry_weight" -> "重量"
                        "thickness" -> "厚度"
                        "screen_size" -> "屏幕尺寸"
                        "battery_runtime_socpk_5", "battery_runtime_audio" -> "实测续航"
                        "charging_duration_full" -> "充满时长"
                        "charging_input_energy" -> "充电输入能量"
                        "purchase_cost" -> "商品报价"
                        else -> pair.metric
                    }
                    Text("$metric · ${pair.products.joinToString(" / ")}", style = MaterialTheme.typography.titleSmall)
                    Text(when (pair.priority) {
                        "conditions_differ" -> "优先核对：已知口径有差异"
                        "verify_conditions" -> "优先核对：需检查条件或补充证据"
                        else -> "常规核对"
                    }, style = MaterialTheme.typography.bodySmall)
                    pair.refs.forEachIndexed { refIndex, ref ->
                        TextButton(onClick = { onEvidence(listOf(ref)) },
                            modifier = Modifier.testTag("triage_ref_${index}_$refIndex")) {
                            Text("查看证据 ${refIndex + 1} · ${pair.products[refIndex]}")
                        }
                    }
                }
                if (value.items.size > 3) TextButton(onClick = { expanded = !expanded }) {
                    Text(if (expanded) "收起" else "查看其余核查项")
                }
                if (value.truncated) Text("此处展示优先的 12 对记录。", style = MaterialTheme.typography.bodySmall)
            }
        }
    }
}

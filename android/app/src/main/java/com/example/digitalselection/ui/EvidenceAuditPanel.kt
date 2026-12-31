package com.example.digitalselection.ui

import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import com.example.digitalselection.model.*

internal const val AUDIT_PAGE_SIZE = 5

internal fun auditMatchesResult(report: EvidenceAuditReport, result: AnalysisResult): Boolean =
    report.taskId == result.taskId && report.runId == result.runId &&
        report.revision == result.revision && report.resultId == result.id

internal fun filterAuditGroups(groups: List<AuditGroupView>, filter: String): List<AuditGroupView> =
    if (filter == "all") groups else groups.filter { it.status == filter }

internal fun <T> auditPage(items: List<T>, page: Int, size: Int = AUDIT_PAGE_SIZE): List<T> {
    require(size>0)
    if(items.isEmpty()) return emptyList()
    val from=page.coerceIn(0,(items.size-1)/size)*size
    return items.subList(from,from+minOf(size,items.size-from))
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun AuditPager(total:Int,page:Int,size:Int,tag:String,onPage:(Int)->Unit) {
    if(total<=size) return
    val last=(total-1)/size
    val current=page.coerceIn(0,last)
    FlowRow(horizontalArrangement=Arrangement.spacedBy(6.dp)) {
        TextButton({onPage(current-1)},enabled=current>0,modifier=Modifier.testTag(tag+"_prev")) { Text("上一批") }
        Text("第 ${current+1} / ${last+1} 批")
        TextButton({onPage(current+1)},enabled=current<last,modifier=Modifier.testTag(tag+"_next")) { Text("下一批") }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
fun EvidenceAuditPanel(state: AnalysisState,onEvidence:(List<EvidenceRef>)->Unit,onRefresh:()->Unit,onScreenshot:()->Unit,onLink:()->Unit) {
    val result=state.result ?: return
    Column(verticalArrangement=Arrangement.spacedBy(14.dp),modifier=Modifier.testTag("evidence_audit_panel")) {
        Text("核对与资料缺口",style=MaterialTheme.typography.titleLarge)
        if(state.auditLoading) LinearProgressIndicator(Modifier.fillMaxWidth())
        state.auditError?.let { Text(it,color=MaterialTheme.colorScheme.tertiary) }
        if(!state.resultIsCurrent) { Text("等待当前版本完成后更新核对记录。");return@Column }
        val report=state.audit
        if(report!=null && !auditMatchesResult(report,result)) {
            Text("核对记录不属于当前结果，等待重新核对。",modifier=Modifier.testTag("audit_version_mismatch"))
        } else if(report!=null) {
            var filter by rememberSaveable(result.id) { mutableStateOf("all") }
            var page by rememberSaveable(result.id,filter) { mutableIntStateOf(0) }
            var actionPage by rememberSaveable(result.id) { mutableIntStateOf(0) }
            val filtered=remember(report.groups,filter) { filterAuditGroups(report.groups,filter) }
            val visible=remember(filtered,page) { auditPage(filtered,page) }
            Text("可比较 ${report.counts["comparable"] ?: 0} · 仅参考 ${report.counts["reference_only"] ?: 0} · 冲突 ${report.counts["conflict"] ?: 0} · 有缺口 ${report.counts["missing"] ?: 0}")
            FlowRow(horizontalArrangement=Arrangement.spacedBy(6.dp)) {
                listOf("all" to "全部","comparable" to "可比","reference_only" to "仅参考","conflict" to "冲突","missing" to "缺口").forEach { (key,label) ->
                    val count=if(key=="all") report.groups.size else report.groups.count { it.status==key }
                    FilterChip(selected=filter==key,onClick={filter=key;page=0},label={Text("$label $count")},
                        modifier=Modifier.testTag("audit_filter_$key"))
                }
            }
            Text("显示 ${visible.size} / ${filtered.size} 组，可按证据口径逐批核查。",modifier=Modifier.testTag("audit_page_count"))
            if(filtered.isEmpty()) Text("这一类没有当前记录。")
            visible.forEach { group ->
                Card(Modifier.fillMaxWidth()) { Column(Modifier.padding(16.dp),verticalArrangement=Arrangement.spacedBy(8.dp)) {
                    Text(group.title,style=MaterialTheme.typography.titleMedium,modifier=Modifier.semantics { heading() })
                    Text(when(group.status) { "comparable"->"可按标注范围比较";"conflict"->"同口径数值存在冲突";"missing"->"部分商品缺少这一口径";else->"保留记录，暂作参考" },color=MaterialTheme.colorScheme.primary)
                    group.reasons.forEach { Text(it,style=MaterialTheme.typography.bodySmall) }
                    group.context.forEach { Text(it,style=MaterialTheme.typography.bodySmall) }
                    group.records.forEach { record ->
                        val declared=result.declaredEvidence.contains(record.ref)
                        TextButton(onClick={onEvidence(listOf(record.ref))},enabled=declared) {
                            Text("${result.label(record.alternativeId)} · ${record.display}"+(if(record.converted) "（已换算单位）" else "")+
                                if(declared) " · 查看依据" else " · 引用待核对")
                        }
                    }
                    if(group.missing.isNotEmpty()) Text("待补充："+group.missing.joinToString { result.label(it) },style=MaterialTheme.typography.bodySmall)
                } }
            }
            AuditPager(filtered.size,page,AUDIT_PAGE_SIZE,"audit_page") { page=it }
            Text("补充资料建议",style=MaterialTheme.typography.titleMedium)
            auditPage(report.actions,actionPage).forEach { action ->
                Text(action.message,style=MaterialTheme.typography.bodySmall)
                OutlinedButton(onClick={when(action.kind){"add_screenshot"->onScreenshot();"refresh_sources"->onRefresh();else->onLink()}},enabled=!state.busy) {
                    Text(when(action.kind){"add_screenshot"->"补充报价截图";"refresh_sources"->"重新读取来源";else->"补充测评链接"})
                }
            }
            AuditPager(report.actions.size,actionPage,AUDIT_PAGE_SIZE,"audit_action_page") { actionPage=it }
            Text("核对记录对应当前结果版本。补充资料由你确认后执行。",style=MaterialTheme.typography.bodySmall)
        }
        if(state.auditError!=null || (report!=null && !auditMatchesResult(report,result))) TextButton(onClick=onRefresh,enabled=!state.busy){Text("刷新分析生成核对记录")}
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
                            Text("查看证据 ${refIndex + 1} · ${pair.products.getOrNull(refIndex) ?: "记录"}")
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

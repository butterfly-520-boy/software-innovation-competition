package com.example.digitalselection.ui

import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.*
import androidx.compose.ui.unit.dp
import com.example.digitalselection.model.*

@OptIn(ExperimentalLayoutApi::class)
@Composable
fun AgentPanel(controller: AgentCoordinator, result: AnalysisResult, canStart: Boolean,
               onViewResult: () -> Unit, onScreenshot: () -> Unit, onLink: () -> Unit) {
    val state by controller.state.collectAsState()
    var goal by rememberSaveable(result.taskId) { mutableStateOf("核对当前证据，优先补查官方规格与媒体实测；无法确认时说明缺口。") }
    var quick by rememberSaveable(result.taskId) { mutableStateOf(false) }
    val job = state.job?.takeIf { it.taskId == result.taskId }
    var expanded by rememberSaveable(job?.id) { mutableStateOf(false) }
    val current = job?.let {
        it.resultId == result.id && it.expectedRevision == result.revision && it.expectedRunId == result.runId
    } == true
    OutlinedCard(Modifier.fillMaxWidth().testTag("agent_panel")) {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Text("智能补查", modifier = Modifier.semantics { heading() }, style = MaterialTheme.typography.titleMedium)
            Text("由本地或已配置模型选择资料工具；是否补查成功，以本轮可回查的原始证据为准。",
                style = MaterialTheme.typography.bodySmall)
            val model = state.model
            Text(when {
                state.modelChecking -> "正在核对模型服务"
                model == null -> "模型状态待确认"
                else -> "${model.model} · ${if(model.location=="local_pc") "电脑本地推理" else "已配置模型服务"} · ${if(model.ready) "就绪" else "未启动"}"
            }, style = MaterialTheme.typography.labelMedium, modifier = Modifier.testTag("agent_model_state")
                .semantics { liveRegion = LiveRegionMode.Polite })
            if (job?.active != true) {
                OutlinedTextField(value = goal, onValueChange = { if (it.length <= 300) goal = it },
                    enabled = !state.loading && !state.recoveryRequired, label = { Text("本轮关注什么") },
                    modifier = Modifier.fillMaxWidth().testTag("agent_goal"), maxLines = 4,
                    supportingText = { Text("${goal.length}/300 字") })
                FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    FilterChip(selected = quick, onClick = { quick = true }, label = { Text("快速核查") })
                    FilterChip(selected = !quick, onClick = { quick = false }, label = { Text("标准补查") })
                }
                Text(if (quick) "上限：3次模型决策、2次来源查询、90秒" else "上限：5次模型决策、4次来源查询、180秒",
                    style = MaterialTheme.typography.labelMedium)
                Button(onClick = { controller.start(result, goal, quick) },
                    enabled = canStart && state.canSubmit() && goal.isNotBlank() && state.model?.ready == true,
                    modifier = Modifier.fillMaxWidth().testTag("start_agent")) { Text("开始自动补查") }
            } else {
                LinearProgressIndicator(Modifier.fillMaxWidth())
                Text(if (job.state == "queued") "正在等待补查执行器" else "正在核查资料，完成后更新分析结果")
                OutlinedButton(onClick = controller::cancel, enabled = !state.stopping,
                    modifier = Modifier.fillMaxWidth().testTag("cancel_agent")) {
                    Text(if (state.stopping) "正在请求停止" else "停止补查")
                }
            }
            if (state.model?.ready != true) TextButton(onClick = controller::checkModel,
                enabled = !state.modelChecking) { Text("重新检查模型") }
            if (state.loading) LinearProgressIndicator(Modifier.fillMaxWidth())
            state.error?.let {
                Text(it, color = MaterialTheme.colorScheme.error, modifier = Modifier.semantics { liveRegion = LiveRegionMode.Polite })
                TextButton(onClick = controller::reconnect, enabled = !state.stopping,
                    modifier = Modifier.testTag("agent_reconnect")) { Text("重连并恢复补查记录") }
            }
            state.modelError?.let { Text(it, style = MaterialTheme.typography.bodySmall) }
            if (state.recoveryRequired) Text("尚未确认请求状态；先读取后台记录再提交新任务。",
                modifier = Modifier.testTag("agent_recover_required"), color = MaterialTheme.colorScheme.error)
            job?.let {
                Text(jobStatusText(it.state), style = MaterialTheme.typography.titleSmall,
                    modifier = Modifier.testTag("agent_state").semantics { heading(); liveRegion = LiveRegionMode.Polite })
                FlowRow(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                    Text("模型 ${it.usage["model_calls"] ?: 0}/${it.limits["model_calls"] ?: "?"}", style = MaterialTheme.typography.labelMedium)
                    Text("工具 ${it.usage["tool_calls"] ?: 0}/${it.limits["tool_calls"] ?: "?"}", style = MaterialTheme.typography.labelMedium)
                    Text("来源 ${it.usage["source_reads"] ?: 0}/${it.limits["source_reads"] ?: "?"}", style = MaterialTheme.typography.labelMedium)
                }
                it.reason?.let { reason -> Text(reason, style = MaterialTheme.typography.bodySmall) }
                if (!current) {
                    Text("记录与当前显示的分析版本不同，仅供查看执行历史；不展示为当前新结论。",
                        modifier = Modifier.testTag("agent_stale_notice"), style = MaterialTheme.typography.bodyMedium)
                    TextButton(onClick = onViewResult, enabled = canStart) { Text("读取当前分析结果") }
                }
                TextButton(onClick = { expanded = !expanded }, modifier = Modifier.testTag("agent_records")
                    .semantics { stateDescription = if (expanded) "已展开" else "已收起" }) {
                    Text(if (expanded) "收起执行记录" else "查看执行记录（${it.events.size}）")
                }
                (if (expanded) it.events else it.events.takeLast(1)).forEach { event ->
                    val label = when(event.tool) {
                        "inspect_evidence" -> "核对证据"
                        "discover_official_sources" -> "查找官网资料"
                        "discover_media_tests" -> "查找媒体实测"
                        "refresh_analysis" -> "刷新分析"
                        "add_discovered_source" -> "补充来源"
                        "request_user_input" -> "请求补充"
                        "finish" -> "结束"
                        else -> "执行检查"
                    }
                    Text("${event.sequence}. $label · ${eventStatusText(event.status)}", style = MaterialTheme.typography.labelMedium)
                    Text(event.message, style = MaterialTheme.typography.bodySmall)
                }
                if (current && !state.recoveryRequired) {
                    it.requests.forEach { request -> Text(request, color = MaterialTheme.colorScheme.tertiary) }
                    if (it.requests.isNotEmpty()) FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        TextButton(onClick = onScreenshot, enabled = canStart) { Text("补充截图") }
                        TextButton(onClick = onLink, enabled = canStart) { Text("补充链接") }
                    }
                }
            }
            Text("模型决策可离线；读取购物与媒体网站需要联网。停止不会撤销已提交的资料分析。",
                style = MaterialTheme.typography.labelMedium)
        }
    }
}

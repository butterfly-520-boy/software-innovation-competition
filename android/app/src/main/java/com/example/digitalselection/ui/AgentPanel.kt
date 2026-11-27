package com.example.digitalselection.ui

import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.unit.dp
import com.example.digitalselection.model.*

@Composable
fun AgentPanel(controller:AgentCoordinator,result:AnalysisResult,canStart:Boolean,onViewResult:()->Unit,onScreenshot:()->Unit,onLink:()->Unit) {
    val state by controller.state.collectAsState()
    var goal by rememberSaveable(result.taskId) { mutableStateOf("核对当前证据，优先补查官方规格与媒体实测；无法确认时说明缺口。") }
    var quick by rememberSaveable(result.taskId) { mutableStateOf(false) };var expanded by rememberSaveable(result.taskId) { mutableStateOf(false) }
    val job=state.job
    OutlinedCard(Modifier.fillMaxWidth().testTag("agent_panel")) { Column(Modifier.padding(16.dp),verticalArrangement=Arrangement.spacedBy(8.dp)) {
        Text("智能补查",style=MaterialTheme.typography.titleMedium)
        Text("由本地模型选择资料工具，补查过程可查看、可停止。结果仍以原始证据为准。",style=MaterialTheme.typography.bodySmall)
        state.model?.let { Text("${it.model} · ${if(it.location=="local_pc") "电脑本地推理" else "已配置模型服务"} · ${if(it.ready) "就绪" else "未启动"}",style=MaterialTheme.typography.labelMedium) }
        if(job?.active!=true) {
            OutlinedTextField(value=goal,onValueChange={if(it.length<=300)goal=it},label={Text("本轮关注什么")},modifier=Modifier.fillMaxWidth().testTag("agent_goal"),maxLines=3)
            Row(horizontalArrangement=Arrangement.spacedBy(8.dp)) {
                FilterChip(selected=quick,onClick={quick=true},label={Text("快速核查")})
                FilterChip(selected=!quick,onClick={quick=false},label={Text("标准补查")})
            }
            Text(if(quick) "上限：3次模型决策、2次来源查询、90秒" else "上限：5次模型决策、4次来源查询、180秒",style=MaterialTheme.typography.labelSmall)
            Button(onClick={controller.start(result,goal,quick)},enabled=canStart && !state.loading && goal.isNotBlank() && state.model?.ready==true,modifier=Modifier.testTag("start_agent")){Text("开始自动补查")}
        } else {
            LinearProgressIndicator(Modifier.fillMaxWidth())
            Text(if(job.state=="queued") "正在等待补查执行器" else "正在核查资料，完成后更新分析结果")
            OutlinedButton(onClick=controller::cancel,modifier=Modifier.testTag("cancel_agent")){Text("停止补查")}
        }
        if(state.model?.ready!=true) TextButton(onClick=controller::checkModel){Text("重新检查模型")}
        if(state.loading) LinearProgressIndicator(Modifier.fillMaxWidth())
        state.error?.let { Text(it,color=MaterialTheme.colorScheme.error);TextButton(onClick=controller::reconnect){Text("重连并恢复补查记录")} }
        job?.let {
            Text(when(it.state){"completed"->"本轮已结束";"needs_input"->"需要补充资料";"cancelled"->"已停止";"budget_exhausted"->"已达本轮额度";"superseded"->"分析已变化，旧补查已停止";"failed"->"本轮未完成";else->"执行中"},style=MaterialTheme.typography.titleSmall,modifier=Modifier.testTag("agent_state"))
            Text("模型 ${it.usage["model_calls"] ?: 0}/${it.limits["model_calls"]} · 工具 ${it.usage["tool_calls"] ?: 0}/${it.limits["tool_calls"]} · 来源查询 ${it.usage["source_reads"] ?: 0}/${it.limits["source_reads"]}",style=MaterialTheme.typography.labelSmall)
            it.reason?.let { reason->Text(reason,style=MaterialTheme.typography.bodySmall) }
            if(it.baseResultId!=result.id && it.resultId!=result.id)Text("以下记录对应此前的分析版本。",style=MaterialTheme.typography.labelSmall)
            if(it.resultId!=result.id && it.resultId!=it.baseResultId) TextButton(onClick=onViewResult){Text("读取补查后的分析结果")}
            TextButton(onClick={expanded=!expanded},modifier=Modifier.testTag("agent_records")){Text(if(expanded) "收起执行记录" else "查看执行记录（${it.events.size}）")}
            (if(expanded)it.events else it.events.takeLast(1)).forEach { event->
                Text("${event.sequence}. ${when(event.tool){"inspect_evidence"->"核对证据";"discover_official_sources"->"查找官网资料";"discover_media_tests"->"查找媒体实测";"refresh_analysis"->"刷新分析";"add_discovered_source"->"补充来源";"request_user_input"->"请求补充";"finish"->"结束";else->"执行检查"}}",style=MaterialTheme.typography.labelMedium)
                Text(event.message,style=MaterialTheme.typography.bodySmall)
            }
            it.requests.forEach { request->Text(request,color=MaterialTheme.colorScheme.tertiary) }
            if(it.requests.isNotEmpty())Row(horizontalArrangement=Arrangement.spacedBy(8.dp)) {
                TextButton(onClick=onScreenshot,enabled=canStart){Text("补充截图")};TextButton(onClick=onLink,enabled=canStart){Text("补充链接")}
            }
        }
        Text("模型决策可离线；读取购物与媒体网站需要联网。停止不会撤销已提交的资料分析。",style=MaterialTheme.typography.labelSmall)
    } }
}

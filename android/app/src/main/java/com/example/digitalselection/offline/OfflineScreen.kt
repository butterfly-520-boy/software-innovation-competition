package com.example.digitalselection.offline

import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.unit.dp
import com.example.digitalselection.ui.theme.WorkspaceBackdrop
import com.example.digitalselection.ui.theme.WorkspaceLead

@Composable
fun OfflineScreen(controller:OfflineController,onBack:()->Unit) {
    val state by controller.state.collectAsState();var goal by remember{mutableStateOf("核对已有证据，告诉我还缺少哪些资料，并列出补查计划。")}
    val picker=rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()){uri->if(uri!=null)controller.import(uri)}
    LaunchedEffect(controller){controller.reload()}
    WorkspaceBackdrop {
    LazyColumn(Modifier.fillMaxSize().safeDrawingPadding().testTag("offline_screen"),contentPadding=PaddingValues(20.dp),verticalArrangement=Arrangement.spacedBy(14.dp)) {
        item {
            TextButton(onClick=onBack){Text("返回工作台")}
            WorkspaceLead("手机离线证据", "${state.snapshots.size} 份本机档案")
        }
        
        item {OutlinedCard(Modifier.fillMaxWidth()){Column(Modifier.padding(16.dp),verticalArrangement=Arrangement.spacedBy(8.dp)){
            Text("本机模型",style=MaterialTheme.typography.titleMedium)
            Text(if(state.model.present) "${state.model.name} · ${state.model.bytes/1048576}MB · ${if(state.model.verified) "文件已校验" else "文件不完整"}" else "尚未导入模型")
            Text("支持清单：Qwen3 1.7B / 4B Q4_K_M。将准备好的GGUF复制到手机后导入。首次会复制到App私有空间并校验完整性。",style=MaterialTheme.typography.bodySmall)
            Row(horizontalArrangement=Arrangement.spacedBy(6.dp)){
                OutlinedButton(onClick={picker.launch(arrayOf("*/*"))},enabled=!state.busy,modifier=Modifier.testTag("import_phone_model")){Text("导入模型")}
                TextButton(onClick=controller::unload,enabled=!state.busy){Text("释放内存")}
                TextButton(onClick=controller::deleteModel,enabled=!state.busy && state.model.present){Text("移除")}
            }
        }}}
        item {Text("手机已保存的分析（最多10份）",style=MaterialTheme.typography.titleMedium)}
        if(state.snapshots.isEmpty())item{Text("暂无离线资料。联网完成商品分析与证据核对后，会自动保存到这部手机。")}
        items(state.snapshots,key={it.resultId}){snapshot->
            OutlinedCard(onClick={controller.select(snapshot)},enabled=!state.busy,modifier=Modifier.fillMaxWidth().testTag("offline_snapshot_${snapshot.resultId}")){
                Column(Modifier.padding(12.dp)){Text(snapshot.products.joinToString(" / "));Text("保存于 ${snapshot.savedAt} · ${snapshot.groups.size}组证据${if(state.selected?.resultId==snapshot.resultId) " · 已选中" else ""}",style=MaterialTheme.typography.labelSmall)}
            }
        }
        state.selected?.let{snapshot->
            item {Text("已保存的证据口径",style=MaterialTheme.typography.titleMedium);Text("可比较 ${snapshot.counts["comparable"] ?: 0} · 仅参考 ${snapshot.counts["reference_only"] ?: 0} · 冲突 ${snapshot.counts["conflict"] ?: 0} · 缺失 ${snapshot.counts["missing"] ?: 0}")}
            item {
                OutlinedTextField(value=goal,onValueChange={if(it.length<=300)goal=it},label={Text("本轮关注什么")},modifier=Modifier.fillMaxWidth().testTag("offline_goal"),maxLines=3)
                Button(onClick={controller.run(goal)},enabled=!state.busy && state.model.verified && goal.isNotBlank(),modifier=Modifier.testTag("run_phone_model")){Text("使用手机模型核查")}
                if(state.busy){LinearProgressIndicator(Modifier.fillMaxWidth());OutlinedButton(onClick=controller::cancel,modifier=Modifier.testTag("stop_phone_model")){Text("停止本机处理")}}
                Text(state.phase,modifier=Modifier.testTag("offline_phase"));state.error?.let{Text(it,color=MaterialTheme.colorScheme.error,modifier=Modifier.testTag("offline_error"))}
            }
            state.plan?.takeIf{it.resultId==snapshot.resultId}?.let{plan->
                item {Text("离线核查与待补资料",style=MaterialTheme.typography.titleMedium);Text("${plan.steps.size}步 · ${plan.elapsedMs/1000.0}秒 · ${plan.model} · ${plan.state}",modifier=Modifier.testTag("offline_plan_status"))}
                items(plan.steps){step->Card(Modifier.fillMaxWidth()){Column(Modifier.padding(14.dp)){Text(step.message);step.action.group_id?.let{id->snapshot.groups.find{it.id==id}?.let{Text("对应：${it.title}",style=MaterialTheme.typography.labelMedium)}}}}}
            }
            items(snapshot.groups,key={it.id}){group->OutlinedCard(Modifier.fillMaxWidth().testTag("offline_group_${group.id}")){Column(Modifier.padding(14.dp),verticalArrangement=Arrangement.spacedBy(6.dp)){
                Text(group.title,style=MaterialTheme.typography.titleMedium)
                Text(when(group.status){"comparable"->"可按标注口径比较";"conflict"->"存在冲突";"missing"->"资料不全";else->"仅作参考"})
                group.reasons.forEach{Text(it,style=MaterialTheme.typography.bodySmall)}
                group.records.forEach{Text("${it.label} · ${it.display}");Text("证据 ${it.evidenceId} · v${it.version}",style=MaterialTheme.typography.labelSmall)}
            }}}
            item {Text("以上为保存时的资料，不能当作实时价格；模型只能引用已有证据组，不能新增测量数值。",style=MaterialTheme.typography.bodySmall);TextButton(onClick={controller.delete(snapshot)},enabled=!state.busy){Text("删除这份离线资料")}}
        }
        if(state.selected==null){item{if(state.busy)LinearProgressIndicator(Modifier.fillMaxWidth());Text(state.phase);state.error?.let{Text(it,color=MaterialTheme.colorScheme.error)}}}
    }
    }
}

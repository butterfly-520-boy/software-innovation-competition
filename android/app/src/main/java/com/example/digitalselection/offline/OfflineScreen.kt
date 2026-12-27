package com.example.digitalselection.offline

import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.example.digitalselection.model.localTimestamp
import com.example.digitalselection.ui.theme.WorkspaceBackdrop
import com.example.digitalselection.ui.theme.WorkspaceLead

@Composable
fun OfflineScreen(controller: OfflineController, onBack: () -> Unit, preferred: String? = null,
                  onOpenEvidence: ((List<com.example.digitalselection.model.EvidenceRef>) -> Unit)? = null) {
    val state by controller.state.collectAsState()
    var goal by remember { mutableStateOf("核对已有证据，列出还需要补查的资料。") }
    val choose = rememberLauncherForActivityResult(ActivityResultContracts.OpenDocument()) { if (it != null) controller.import(it) }
    val colors = MaterialTheme.colorScheme
    var showArchives by remember { mutableStateOf(false) }
    LaunchedEffect(controller, preferred) { controller.reload(preferred) }
    WorkspaceBackdrop {
        LazyColumn(Modifier.fillMaxSize().safeDrawingPadding().testTag("offline_screen"),
            contentPadding = PaddingValues(18.dp), verticalArrangement = Arrangement.spacedBy(13.dp)) {
            item {
                TextButton(onClick = onBack, contentPadding = PaddingValues(0.dp)) { Text("‹  返回工作台") }
                WorkspaceLead("离线档案", "${state.snapshots.size} 份手机本地记录")
            }
            if (state.snapshots.isEmpty()) item {
                Text("联网完成一次分析和证据核对后，资料会保存到手机。", style = MaterialTheme.typography.bodyMedium)
            }
            if (state.busy || state.error != null || state.phase.isNotBlank()) item {
                if (state.busy) LinearProgressIndicator(Modifier.fillMaxWidth())
                Text(state.phase, modifier = Modifier.testTag("offline_phase"), style = MaterialTheme.typography.bodySmall)
                state.error?.let { Text(it, color = colors.error, modifier = Modifier.testTag("offline_error")) }
                if (state.busy) TextButton(onClick = controller::cancel, modifier = Modifier.testTag("stop_phone_model")) { Text("停止处理") }
            }
            if (state.snapshots.size > 1) item {
                TextButton({ showArchives = !showArchives }) { Text(if (showArchives) "收起档案" else "切换档案 · ${state.snapshots.size} 份") }
            }
            items(if (showArchives) state.snapshots else listOfNotNull(state.selected), key = { it.resultId }) { item ->
                val selected = state.selected?.resultId == item.resultId
                Surface(onClick = { controller.select(item); showArchives = false }, enabled = !state.busy,
                    modifier = Modifier.fillMaxWidth().testTag("offline_snapshot_${item.resultId}"),
                    color = if (selected) colors.primaryContainer else colors.surface, shape = RoundedCornerShape(14.dp)) {
                    Row(Modifier.padding(14.dp), verticalAlignment = Alignment.CenterVertically) {
                        Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                            Text(item.products.joinToString(" / "), fontWeight = FontWeight.Bold, maxLines = 2)
                            Text("${localTimestamp(item.savedAt)} · ${item.groups.size} 组证据", style = MaterialTheme.typography.labelSmall)
                        }
                        Text(if (selected) "当前" else "›", color = colors.primary, fontWeight = FontWeight.Bold)
                    }
                }
            }
            if (state.selected?.checks?.isNotEmpty() == true) item(key = "field_check") {
                ArchiveInspector(state, controller, onOpenEvidence.takeIf { preferred == state.selected?.resultId })
            } else if (state.selected != null) item {
                Text("旧档案只有核对摘要。联网刷新原任务后可逐项复核。", style = MaterialTheme.typography.bodySmall)
            }
            if (com.example.digitalselection.BuildConfig.DEBUG) item(key = "gap_lab") { GapLab(state, controller) }
            item {
                Surface(Modifier.fillMaxWidth(), shape = RoundedCornerShape(15.dp), color = colors.surfaceContainer) {
                    Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                        Text("本机核查模型", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold)
                        Text(if (state.model.present) "${state.model.name} · ${state.model.bytes / 1048576} MB · ${if (state.model.verified) "已校验" else "文件不完整"}"
                            else "导入清单内的 Qwen3 1.7B 或 4B Q4_K_M GGUF", style = MaterialTheme.typography.bodyMedium)
                        Row(horizontalArrangement = Arrangement.spacedBy(5.dp)) {
                            FilledTonalButton(onClick = { choose.launch(arrayOf("*/*")) }, enabled = !state.busy,
                                modifier = Modifier.testTag("import_phone_model")) { Text("导入模型") }
                            TextButton(onClick = controller::unload, enabled = !state.busy) { Text("释放内存") }
                            if (state.model.present) TextButton(onClick = controller::deleteModel, enabled = !state.busy) { Text("移除") }
                        }
                    }
                }
            }
            state.selected?.let { archive ->
                item {
                    Text("核查这份档案", style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold)
                    Text("可比较 ${archive.counts["comparable"] ?: 0} · 缺失 ${archive.counts["missing"] ?: 0}",
                        style = MaterialTheme.typography.bodySmall, color = colors.onSurfaceVariant)
                    OutlinedTextField(value = goal, onValueChange = { if (it.length <= 300) goal = it },
                        label = { Text("关注什么") }, modifier = Modifier.fillMaxWidth().testTag("offline_goal"), maxLines = 3)
                    Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                        Button(onClick = { controller.run(goal) }, enabled = !state.busy && state.model.verified && goal.isNotBlank(),
                            modifier = Modifier.testTag("run_phone_model")) { Text("使用手机模型核查") }
                    }
                }
                val plan = state.plan?.takeIf { it.resultId == archive.resultId }
                if (plan != null) {
                    item {
                        Text("补查计划", style = MaterialTheme.typography.titleLarge)
                        Text("${plan.steps.size} 步 · ${plan.elapsedMs / 1000.0} 秒 · ${plan.state}", modifier = Modifier.testTag("offline_plan_status"))
                    }
                    items(plan.steps) { step ->
                        Surface(Modifier.fillMaxWidth(), shape = RoundedCornerShape(12.dp), color = colors.secondaryContainer) {
                            Text(step.message, Modifier.padding(12.dp))
                        }
                    }
                }
                items(archive.groups, key = { it.id }) { group ->
                    var open by remember { mutableStateOf(false) }
                    Surface(onClick = { open = !open }, modifier = Modifier.fillMaxWidth().testTag("offline_group_${group.id}"),
                        shape = RoundedCornerShape(13.dp), color = colors.surface) {
                        Column(Modifier.padding(12.dp), verticalArrangement = Arrangement.spacedBy(5.dp)) {
                            Text(group.title, style = MaterialTheme.typography.titleSmall)
                            Text(when (group.status) { "comparable" -> "可比"; "conflict" -> "存在冲突"; "missing" -> "资料不全"; else -> "仅作参考" }
                                + if (open) " · 收起" else " · 查看原记录", color = colors.primary, style = MaterialTheme.typography.labelSmall)
                            if (open) {
                                group.reasons.forEach { Text(it, style = MaterialTheme.typography.bodySmall) }
                                group.records.forEach { Text("${it.label} · ${it.display} · v${it.version}", style = MaterialTheme.typography.bodySmall) }
                            }
                        }
                    }
                }
                item { TextButton(onClick = { controller.delete(archive) }, enabled = !state.busy) { Text("删除这份档案") } }
            }
        }
    }
}

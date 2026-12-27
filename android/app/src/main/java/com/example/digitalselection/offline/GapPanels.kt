package com.example.digitalselection.offline

import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.example.digitalselection.model.EvidenceRef
import com.google.gson.GsonBuilder
import kotlinx.coroutines.*
import java.util.Locale

private fun Set<String>.names() = joinToString("、") { GapCheck.labels.getValue(it) }.ifEmpty { "未发现缺项" }
private fun duration(nanos: Long?): String = when {
    nanos == null -> "—"
    nanos >= 1_000_000_000 -> String.format(Locale.ROOT, "%.2f 秒", nanos / 1e9)
    nanos < 1000 -> "<0.001 毫秒"
    else -> String.format(Locale.ROOT, "%.3f 毫秒", nanos / 1e6)
}

@Composable
internal fun ArchiveInspector(state: OfflineState, controller: OfflineController, open: ((List<EvidenceRef>) -> Unit)?) {
    val checks = state.selected?.checks.orEmpty()
    val check = checks.getOrNull(state.checkIndex) ?: return
    val rule = remember(check) { GapCheck.rules(check.input) }
    val other = state.secondOpinion
    val colors = MaterialTheme.colorScheme
    Surface(Modifier.fillMaxWidth().testTag("archive_check"), shape = RoundedCornerShape(18.dp), color = colors.surface) {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(9.dp)) {
            Text("下单前核查", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold)
            Text(check.input.product, style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.SemiBold)
            Row(Modifier.horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                checks.forEachIndexed { index, question ->
                    FilterChip(index == state.checkIndex, { controller.selectCheck(index) }, enabled = !state.busy,
                        label = { Text("${index + 1}  ${question.input.product} · ${question.title.substringBefore(" · ")}", maxLines = 1) })
                }
            }
            Text("${check.title}。只核对记录时的字段，机型参考不能确认所选版本，金额不代表当前到手价。",
                style = MaterialTheme.typography.bodySmall, color = colors.onSurfaceVariant)
            check.input.fields.forEach { (key, value) ->
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text(GapCheck.labels.getValue(key), Modifier.weight(.42f), style = MaterialTheme.typography.bodyMedium)
                    Text(value ?: "未确认", Modifier.weight(.58f), color = if (key in rule) colors.tertiary else colors.onSurface,
                        style = MaterialTheme.typography.bodyMedium, fontWeight = FontWeight.SemiBold)
                }
            }
            HorizontalDivider()
            Text("规则提示 · ${rule.names()}", fontWeight = FontWeight.SemiBold)
            rule.forEach { Text(GapCheck.advice.getValue(it), style = MaterialTheme.typography.bodySmall) }
            if (other != null) {
                Text("手机模型 · ${other.missing?.names() ?: "无有效返回"} · ${duration(other.nanos)}", color = colors.primary)
                if (other.missing != null && other.missing != rule) {
                    Text("两种判断有分歧，请查看原始记录。模型不会改写报价和购买理由。", style = MaterialTheme.typography.bodySmall)
                }
            }
            if (open != null && check.refs.isNotEmpty()) {
                TextButton({ open(check.refs) }, enabled = !state.busy) { Text("联网查看依据 · ${check.refs.size} 条") }
            }
            Button(controller::reviewCheck, enabled = !state.busy && state.model.verified,
                modifier = Modifier.fillMaxWidth().testTag("review_current_fields")) { Text("用手机模型独立复核") }
            if (!state.model.verified) Text("导入受支持的模型后可复核。规则提示无需模型。", style = MaterialTheme.typography.bodySmall)
        }
    }
}

@Composable
private fun MethodStats(label: String, stats: GapStats) {
    val total = stats.hits + stats.missed
    Text("$label · 命中 ${stats.hits}/$total · 漏报 ${stats.missed} · 误报 ${stats.falseAlarms}",
        fontWeight = FontWeight.SemiBold, style = MaterialTheme.typography.bodyMedium)
    if (total > 0) LinearProgressIndicator(progress = { stats.hits.toFloat() / total }, modifier = Modifier.fillMaxWidth())
    Text("整题一致 ${stats.exact}/${stats.completed}   中位 ${duration(stats.p50Nanos)}   P95 ${duration(stats.p95Nanos)}",
        style = MaterialTheme.typography.bodySmall)
}

@Composable
internal fun GapLab(state: OfflineState, controller: OfflineController) {
    var expanded by remember { mutableStateOf(state.report != null) }
    var holdout by remember { mutableStateOf(true) }
    var details by remember { mutableStateOf(false) }
    val report = state.report
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var note by remember(report?.startedAt) { mutableStateOf("") }
    val export = rememberLauncherForActivityResult(ActivityResultContracts.CreateDocument("application/json")) { uri ->
        if (uri != null && report != null) scope.launch {
            note = try {
                withContext(Dispatchers.IO) {
                    val json = GsonBuilder().serializeNulls().setPrettyPrinting().create().toJson(report.export())
                    requireNotNull(context.contentResolver.openOutputStream(uri, "wt")).bufferedWriter().use { it.write(json) }
                }
                "报告已导出"
            } catch (e: CancellationException) { throw e }
            catch (_: Exception) { "无法写入报告，请重新选择位置" }
        }
    }
    OutlinedCard(Modifier.fillMaxWidth().testTag("gap_lab")) {
        Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            TextButton({ expanded = !expanded }, contentPadding = PaddingValues(0.dp)) {
                Text("同题评测  ·  规则与手机模型  ${if (expanded) "收起" else "展开"}")
            }
            if (!expanded && report != null) Text("本机已保留 ${report.rows.size}/${report.requested} 题，可展开查看或导出。",
                style = MaterialTheme.typography.bodySmall)
            if (!expanded) return@Column
            Text("独立题库，不读取个人档案。历史摘要与受控改写均由 AI 标注，未经人工复核。两种方法只看相同字段，答案仅用于计分。",
                style = MaterialTheme.typography.bodySmall)
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                FilterChip(holdout, { holdout = true }, enabled = !state.busy, label = { Text("留出集") })
                FilterChip(!holdout, { holdout = false }, enabled = !state.busy, label = { Text("开发集") })
            }
            val asset = if (holdout) "gap_holdout.json" else "gap_benchmark.json"
            Button({ controller.benchmark(asset, false, true) }, enabled = !state.busy && state.model.verified,
                modifier = Modifier.fillMaxWidth().testTag("run_paired_checks")) { Text("同题运行 · ${if (holdout) 16 else 32} 题") }
            Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                TextButton({ controller.benchmark(asset, true, true) }, enabled = !state.busy && state.model.verified) { Text("先试 5 题") }
                TextButton({ controller.benchmark(asset, false, false) }, enabled = !state.busy) { Text("仅运行规则") }
            }
            Text("模型每题限时 60 秒。退出会停止，已完成的题保留到下一轮写入。", style = MaterialTheme.typography.bodySmall)
            if (report != null) {
                HorizontalDivider()
                val rows = report.rows
                val pairs = rows.filter { it.model?.missing != null && it.rule.missing != null }
                val paired = report.modelName != null
                val display = if (paired) pairs else rows
                val title = if (report.suite == "gap_holdout.json") "留出集" else "开发集"
                val status = when (report.status) { "finished" -> "已结束"; "running" -> "进行中"; "cancelled" -> "已停止"; else -> "中断" }
                Text("$title · $status · 已记录 ${rows.size}/${report.requested}", fontWeight = FontWeight.Bold)
                Text("${report.startedAt.take(19).replace('T',' ')} UTC · ${report.checker} · ${report.sha256.take(10)}", style = MaterialTheme.typography.labelSmall)
                if (paired) Text("${report.modelName} · ${if (report.warmStart == true) "已加载" else "加载 " + duration(report.loadingNanos)}",
                    style = MaterialTheme.typography.bodySmall)
                Text("计分 ${display.size} 题  规则失败 ${rows.count { it.rule.error != null }}  模型失败 ${rows.count { it.model?.error != null }}",
                    style = MaterialTheme.typography.bodySmall)
                if (display.isNotEmpty()) {
                    MethodStats("规则", gapStats(display, false))
                    if (paired) MethodStats("手机模型", gapStats(display, true))
                }
                Text("按字段记命中，未完成的题不计分。计时含提示构造和解析，不含模型加载。", style = MaterialTheme.typography.bodySmall)
                if (rows.isNotEmpty()) {
                    TextButton({ details = !details }) { Text(if (details) "收起明细" else "逐题查看") }
                    if (details) rows.forEach { row ->
                        Text("${row.case.id} · ${row.case.input.product} · ${if (row.case.kind == "controlled") "受控改写" else "历史摘要"}",
                            fontWeight = FontWeight.SemiBold, style = MaterialTheme.typography.bodySmall)
                        Text(row.case.input.fields.entries.joinToString("  ") { "${GapCheck.labels[it.key]} ${it.value ?: "空"}" },
                            style = MaterialTheme.typography.bodySmall)
                        Text("标注 ${row.case.expected.names()}\n规则 ${row.rule.missing?.names() ?: "失败"} · ${duration(row.rule.nanos)}" +
                            (row.model?.let { "\n模型 ${it.missing?.names() ?: "失败"} · ${duration(it.nanos)}" } ?: ""),
                            style = MaterialTheme.typography.bodySmall)
                    }
                    OutlinedButton({ export.launch("gap-${report.suite}") }, enabled = !state.busy) { Text("导出本轮 JSON") }
                    if (note.isNotEmpty()) Text(note)
                }
            }
        }
    }
}

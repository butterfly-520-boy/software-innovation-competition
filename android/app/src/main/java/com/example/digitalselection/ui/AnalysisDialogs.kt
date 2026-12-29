package com.example.digitalselection.ui

import android.net.Uri
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.example.digitalselection.data.IncomingShare
import com.example.digitalselection.model.*
import java.net.URI

@Composable
internal fun AnalysisWorkspace.ImportDialogs(
    incoming: IncomingShare?, incomingImage: Uri?, onClearShare: () -> Unit,
) {
    val context = LocalContext.current
    if (dialogs.showAgentLink && live && result != null && state.resultIsCurrent) {
        AgentLinkDialog(enabled = !state.busy && !state.screenshotBusy,
            onCancel = { dialogs.showAgentLink = false }) { link ->
            dialogs.showAgentLink = false
            nav.showNewResult = true
            nav.toComparison()
            controller.importShared(link, append = true)
        }
    }
    if (incoming != null) SharedProductDialog(
        incoming, canAppend = state.task != null, disabled = state.busy || state.screenshotBusy || state.checking,
        onNew = { nav.showNewResult = true; nav.page = WorkspacePage.Picks; controller.importShared(incoming, append = false); onClearShare() },
        onAppend = { nav.showNewResult = true; nav.page = WorkspacePage.Picks; controller.importShared(incoming, append = true); onClearShare() },
        onDismiss = onClearShare
    )
    if (incomingImage != null) AlertDialog(onDismissRequest = onClearShare, title = { Text("识别分享的截图") },
        text = { Text("截图会发送到配置的资料服务识别。提交前可核对框选文字和价格。") },
        confirmButton = { Button(onClick = { onClearShare(); nav.page = WorkspacePage.Picks; images.read(incomingImage) },
            enabled = !state.busy && !state.screenshotBusy, modifier = Modifier.testTag("use_shared_screenshot")) { Text("识别截图") } },
        dismissButton = { TextButton(onClick = onClearShare) { Text("取消") } }
    )
    if (dialogs.needProductName) AlertDialog(onDismissRequest = { dialogs.needProductName = false }, title = { Text("补充商品型号") },
        text = {
            OutlinedTextField(draft.supplementaryName, { draft.supplementaryName = it.take(300) },
                modifier = Modifier.fillMaxWidth(), label = { Text("品牌、型号和配置") })
        }, confirmButton = {
            Button(onClick = {
                dialogs.needProductName = false
                nav.showNewResult = true
                controller.append(draft.supplementaryName.trim())
            }, enabled = draft.supplementaryName.trim().length >= 2 && !state.busy) { Text("继续当前分析") }
        }, dismissButton = { TextButton(onClick = { dialogs.needProductName = false }) { Text("取消") } }
    )
    if (dialogs.showStores) AlertDialog(onDismissRequest = { dialogs.showStores = false }, title = { Text("选择商城") },
        text = { Column {
            Text("在商品页分享链接，或复制链接后回到本 App。")
            listOf("京东" to "https://m.jd.com/", "淘宝" to "https://m.taobao.com/").forEach { (name, url) ->
                TextButton(onClick = {
                    dialogs.showStores = false
                    if (!openShoppingPage(context, url, darkTheme)) draft.importError = "无法打开$name。"
                }) { Text("打开$name") }
            }
        } },
        confirmButton = { TextButton(onClick = { dialogs.showStores = false }) { Text("取消") } }
    )
}

@Composable
internal fun AnalysisWorkspace.ConnectionAndEvidenceDialogs(
    baseUrl: String, onAddress: (String) -> Unit,
) {
    val context = LocalContext.current
    if (dialogs.showConnection) ConnectionDialog(baseUrl, onDismiss = { dialogs.showConnection = false }, onSave = {
        dialogs.showConnection = false
        if (it.trimEnd('/') == baseUrl.trimEnd('/')) controller.checkConnection() else onAddress(it)
    })
    if (dialogs.pendingRefs.isNotEmpty()) AlertDialog(onDismissRequest = { dialogs.pendingRefs = emptyList() }, title = { Text("选择核查记录") },
        text = { Column(Modifier.verticalScrollCompat()) { dialogs.pendingRefs.forEachIndexed { index, ref ->
            TextButton(onClick = { dialogs.pendingRefs = emptyList(); controller.openEvidence(ref) }) { Text("证据 ${index + 1} · 版本 ${ref.version}") }
        } } }, confirmButton = { TextButton(onClick = { dialogs.pendingRefs = emptyList() }) { Text("关闭") } })
    if (state.screenshotDialog) ScreenshotReviewDialog(state,controller::closeScreenshot,controller::confirmScreenshot)
    if (state.evidenceDialog) AlertDialog(onDismissRequest = controller::closeEvidence, title = { Text("证据详情") },
        text = {
            Column(Modifier.verticalScrollCompat(), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                when {
                    state.evidenceLoading -> CircularProgressIndicator()
                    state.evidenceError != null -> Text(state.evidenceError.orEmpty())
                    state.evidence != null -> state.evidence?.let { evidence ->
                        val reviewedVersion=evidence.conditionValues["ocr_revision"]
                        Text(if(evidence.assetId!=null && reviewedVersion!=null) "用户截图 · 核对记录第${reviewedVersion}版" else "${evidence.sourceTitle} · v${evidence.version}", fontWeight = FontWeight.Bold)
                        Text(evidence.value?.display() ?: evidence.description)
                        if(evidence.assetId!=null) {
                            var fullImage by remember(evidence.id) { mutableStateOf(false) }
                            Text("用户截图 · 高亮框是这条证据对应的位置",style=MaterialTheme.typography.bodySmall)
                            ScreenshotPreview(state.evidenceImage,evidence.bbox,crop=!fullImage)
                            TextButton(onClick={fullImage=!fullImage},modifier=Modifier.testTag("toggle_evidence_image")) { Text(if(fullImage) "查看框选区域" else "查看完整截图") }
                        }
                        var technicalDetails by remember(evidence.id) { mutableStateOf(false) }
                        val technical=evidence.conditions.filter { it.contains("SHA256") || it.startsWith("OCR模型") || it.startsWith("图表格式") || it.startsWith("数据集版本") || it.startsWith("原始记录编号") }
                        evidence.conditions.filter { it !in technical && !(evidence.assetId!=null && it.startsWith("核对版本")) }.forEach { Text(it, style = MaterialTheme.typography.bodySmall) }
                        if(technical.isNotEmpty()) {
                            TextButton(onClick={technicalDetails=!technicalDetails},modifier=Modifier.testTag("toggle_evidence_technical")) { Text(if(technicalDetails) "收起技术记录" else "展开技术记录") }
                            if(technicalDetails) technical.forEach { Text(it,style=MaterialTheme.typography.bodySmall) }
                        }
                        Text(evidence.location, style = MaterialTheme.typography.bodySmall)
                        Text("资料类型：${evidenceTypeLabel(evidence.evidenceType)}", style = MaterialTheme.typography.bodySmall)
                        Text("核查状态：${if (evidence.reviewState == "reviewed" && evidence.assetId != null) "用户已核对" else if (evidence.reviewState == "reviewed") "已审核" else "待核对"}", style = MaterialTheme.typography.bodySmall)
                        evidence.sourceUrl?.let { url ->
                            Text(url, style = MaterialTheme.typography.bodySmall)
                            TextButton(onClick = { showShoppingSource(context, url, darkTheme) }) {
                                Text(if (JdCatalogRoutes.owns(url)) "在应用内查看京东原文" else "查看原文")
                            }
                        }
                    }
                }
            }
        }, confirmButton = { TextButton(onClick = controller::closeEvidence) { Text("关闭") } })
}

@Composable
private fun Modifier.verticalScrollCompat() = this.then(Modifier.verticalScroll(rememberScrollState()))

@Composable
private fun ConnectionDialog(baseUrl: String, onDismiss: () -> Unit, onSave: (String) -> Unit) {
    var input by remember { mutableStateOf(baseUrl) }
    var error by remember { mutableStateOf<String?>(null) }
    AlertDialog(onDismissRequest = onDismiss, title = { Text("后端连接") }, text = {
        Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
            Text("USB 联调使用 http://127.0.0.1:8765，并保持电脑后端和端口映射运行。", style = MaterialTheme.typography.bodySmall)
            OutlinedTextField(value = input, onValueChange = { input = it }, label = { Text("服务根地址") }, singleLine = true)
            error?.let { Text(it, color = MaterialTheme.colorScheme.error) }
        }
    }, confirmButton = { TextButton(onClick = {
        val valid = runCatching { URI(input.trim()).let { it.scheme in listOf("http", "https") && it.host != null && it.userInfo == null && it.query == null && it.fragment == null } }.getOrDefault(false)
        if (valid) onSave(input.trim().trimEnd('/')) else error = "请输入有效的 HTTP/HTTPS 服务根地址"
    }) { Text("保存并连接") } }, dismissButton = { TextButton(onClick = onDismiss) { Text("取消") } })
}

private fun evidenceTypeLabel(type: String) = when (type) { "manufacturer_spec" -> "厂商标称"; "retailer_listing" -> "商城网页记录"; "media_report" -> "媒体报告"; "user_provided" -> "用户提供的资料"; "model_estimate" -> "模型估计"; "calculated" -> "程序计算"; else -> type }

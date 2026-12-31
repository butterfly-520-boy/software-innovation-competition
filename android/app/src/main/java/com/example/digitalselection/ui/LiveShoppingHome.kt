package com.example.digitalselection.ui

import android.content.Intent
import android.provider.Settings
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.example.digitalselection.shopping.*
import com.example.digitalselection.ui.theme.WorkspaceAccent
import com.example.digitalselection.ui.theme.workspaceAccent

@Composable
internal fun LiveShoppingHome(
    hasTask: Boolean,
    busy: Boolean,
    onSelect: (JdProduct) -> Unit,
    onFrameEvidence: (ByteArray) -> Unit,
    onOther: () -> Unit
) {
    val reader by JdReader.state.collectAsStateWithLifecycle()
    val context = LocalContext.current
    var preview by remember { mutableStateOf<JdProduct?>(null) }
    var openError by remember { mutableStateOf<String?>(null) }

    Column(Modifier.testTag("shop_entry"), verticalArrangement = Arrangement.spacedBy(18.dp)) {
        val colors = MaterialTheme.colorScheme
        val accent = workspaceAccent(WorkspaceAccent.Candidates)
        Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(18.dp))
            .background(accent.panel).padding(18.dp), verticalArrangement = Arrangement.spacedBy(9.dp)) {
            Text("从京东带入候选", style = MaterialTheme.typography.headlineSmall, color = colors.onPrimaryContainer, fontWeight = FontWeight.ExtraBold)
            Text(if (reader.monitoring) "正在识别京东商品页；选择商品后才提交分析" else "按需开启识别，返回本应用选择想比较的商品",
                color = colors.onPrimaryContainer, style = MaterialTheme.typography.bodyMedium)
            Button(onClick = {
                openError = null
                val action = if (!reader.connected) Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS)
                else context.packageManager.getLaunchIntentForPackage(JD_PACKAGE)
                if (action == null) {
                    openError = "请先安装京东 App"
                } else {
                    if (reader.connected) JdReader.setMonitoring(true)
                    runCatching { context.startActivity(action) }.onFailure {
                        JdReader.setMonitoring(false)
                        openError = "无法打开此入口"
                    }
                }
            }, modifier = Modifier.fillMaxWidth().testTag("open_live_jd"),
                colors = ButtonDefaults.buttonColors(containerColor = colors.tertiary, contentColor = colors.onTertiary)) {
                Text(if (!reader.connected) "设置京东识别权限" else if (reader.monitoring) "继续逛京东" else "打开京东并开始识别")
            }
            if (!reader.connected) Text("在系统设置中启用「数码选购 · 京东识别」。只在你开启识别后读取京东商品页；选中商品才会提交分析。",
                color = colors.onSurfaceVariant, style = MaterialTheme.typography.labelMedium)
            openError?.let { Text(it, color = colors.error, style = MaterialTheme.typography.bodySmall) }
        }

        Row(verticalAlignment = Alignment.CenterVertically) {
            Text("浏览候选", Modifier.weight(1f), style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.SemiBold)
            if (reader.monitoring) TextButton(onClick = { JdReader.setMonitoring(false) }, modifier = Modifier.testTag("stop_jd_reader")) { Text("停止识别") }
            if (reader.products.isNotEmpty()) TextButton(onClick = { JdReader.clear() }) { Text("清空浏览记录") }
        }
        if (reader.products.isEmpty()) {
            Surface(color = colors.surface, shape = RoundedCornerShape(18.dp), modifier = Modifier.fillMaxWidth()) {
                Column(Modifier.padding(18.dp), verticalArrangement = Arrangement.spacedBy(5.dp)) {
                    Text("还没有商品", style = MaterialTheme.typography.titleMedium)
                    Text("进入京东的商品详情页，识别到的商品会出现在这里。", style = MaterialTheme.typography.bodySmall,
                        color = colors.onSurfaceVariant)
                }
            }
        } else {
            LazyRow(horizontalArrangement = Arrangement.spacedBy(10.dp), modifier = Modifier.testTag("jd_product_carousel")) {
                items(reader.products, key = { it.key }) { product ->
                    ElevatedCard(Modifier.width(216.dp)) {
                        val thumbnail = rememberBoundedPreview(product.frame,maxEdge=900,maxPixels=700_000)
                        val bitmap = thumbnail.bitmap?.asImageBitmap()
                        if (bitmap != null) Surface(onClick = { preview = product }, modifier = Modifier.fillMaxWidth().height(190.dp),
                            color = colors.surfaceContainer) {
                            Image(bitmap, "京东商品页原画面，点击放大", Modifier.fillMaxSize(), contentScale = ContentScale.Fit)
                        }
                        if (thumbnail.loading) LinearProgressIndicator(Modifier.fillMaxWidth())
                        Column(Modifier.fillMaxWidth().padding(12.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                            Text(product.title ?: "京东商品 · 截图识别", minLines = 2, maxLines = 2, overflow = TextOverflow.Ellipsis,
                                style = MaterialTheme.typography.titleSmall)
                            product.displayedPrice?.let {
                                Text("¥$it · 页面显示", color = colors.secondary, style = MaterialTheme.typography.labelLarge)
                            }
                            FilledTonalButton(onClick = { onSelect(product) }, enabled = !busy,
                                modifier = Modifier.fillMaxWidth().testTag("use_jd_product")) {
                                Text(when { product.title == null -> "识别截图"; hasTask -> "加入当前对比"; else -> "查看分析" })
                            }
                        }
                    }
                }
            }
        }
        OutlinedButton(onClick = onOther, modifier = Modifier.fillMaxWidth().testTag("open_manual_sources")) {
            Text("粘贴链接 / 导入截图 / 按型号查询")
        }
    }
    preview?.let { product ->
        AlertDialog(onDismissRequest = { preview = null }, title = { Text("京东原画面") },
            text = {
                val full = rememberBoundedPreview(product.frame)
                val bitmap = full.bitmap?.asImageBitmap()
                Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    if (full.loading) LinearProgressIndicator(Modifier.fillMaxWidth())
                    if (!full.loading && bitmap == null) Text("预览暂不可用，仍可将原始画面交给资料服务核对。")
                    bitmap?.let { Image(it, "京东商品页", Modifier.fillMaxWidth().height(380.dp), contentScale = ContentScale.Fit) }
                    product.frame?.let { frame ->
                        TextButton(onClick = { preview = null; onFrameEvidence(frame) }, enabled = !busy,
                            modifier = Modifier.testTag("read_jd_photo_price")) { Text("将原画面交给资料服务核对价格") }
                    }
                }
            },
            confirmButton = {
                TextButton(onClick = { preview = null; onSelect(product) }, enabled = !busy) { Text("选择商品") }
            },
            dismissButton = { TextButton(onClick = { preview = null }) { Text("关闭") } })
    }
}

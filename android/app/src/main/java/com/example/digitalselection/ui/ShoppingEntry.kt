package com.example.digitalselection.ui

import android.content.Context
import android.content.Intent
import android.net.Uri
import android.widget.Toast
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.*
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.example.digitalselection.data.IncomingShare

internal fun openShoppingPage(context: Context, url: String, darkTheme: Boolean): Boolean = runCatching {
    if (JdCatalogRoutes.owns(url)) JdCatalogActivity.open(context, url, darkTheme)
    else {
        val destination = Uri.parse(url)
        if (destination.scheme !in listOf("https", "http") || destination.host == null) return@runCatching false
        context.startActivity(Intent(Intent.ACTION_VIEW, destination))
        true
    }
}.getOrDefault(false)

internal fun showShoppingSource(context: Context, url: String, darkTheme: Boolean) {
    if (!openShoppingPage(context, url, darkTheme)) {
        Toast.makeText(context, "无法打开这条来源", Toast.LENGTH_SHORT).show()
    }
}

@Composable
internal fun ShoppingEntry(
    showSearch: Boolean, hasComparison: Boolean, screenshotEnabled: Boolean,
    onSearch: () -> Unit, onPaste: () -> Unit, onScreenshot: () -> Unit, onStores: () -> Unit
) {
    Surface(
        modifier = Modifier.fillMaxWidth().testTag("shop_entry"),
        color = MaterialTheme.colorScheme.surface,
        shape = RoundedCornerShape(24.dp)
    ) {
        Column(Modifier.padding(18.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
            Text("开始选购", style = MaterialTheme.typography.headlineSmall, fontWeight = FontWeight.Bold)
            if (!showSearch) {
                Surface(onClick = onSearch, shape = RoundedCornerShape(14.dp),
                    color = MaterialTheme.colorScheme.surfaceContainer,
                    modifier = Modifier.fillMaxWidth().testTag("open_product_search")) {
                    Row(Modifier.padding(14.dp), verticalAlignment = Alignment.CenterVertically) {
                        Text("搜索型号或输入商品链接", Modifier.weight(1f), color = MaterialTheme.colorScheme.onSurfaceVariant)
                        Text("›", style = MaterialTheme.typography.titleLarge, color = MaterialTheme.colorScheme.primary)
                    }
                }
            }
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Button(onClick = onPaste, modifier = Modifier.weight(1f).testTag("paste_product_link")) { Text("粘贴链接") }
                OutlinedButton(onClick = onScreenshot, enabled = screenshotEnabled,
                    modifier = Modifier.weight(1f).testTag("upload_screenshot")) { Text("识别截图") }
            }
            HorizontalDivider(color = MaterialTheme.colorScheme.outlineVariant)
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(if (hasComparison) "从商城分享下一件商品即可追加" else "在商品页分享给「数码选购」",
                    modifier = Modifier.weight(1f), style = MaterialTheme.typography.bodySmall)
                TextButton(onClick = onStores, modifier = Modifier.testTag("open_shopping_stores")) { Text("去商城") }
            }
        }
    }
}

@Composable
internal fun SharedProductDialog(
    share: IncomingShare, canAppend: Boolean, disabled: Boolean,
    onNew: () -> Unit, onAppend: () -> Unit, onDismiss: () -> Unit
) {
    AlertDialog(onDismissRequest = onDismiss, title = { Text("导入商城商品") }, text = {
        Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Text(share.title.ifBlank { "已收到商品链接" }, style = MaterialTheme.typography.titleMedium,
                maxLines = 3, overflow = TextOverflow.Ellipsis)
            share.url?.let { Text(it, maxLines = 2, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.bodySmall) }
            if (disabled) Text("当前任务正在处理，完成后可导入。", style = MaterialTheme.typography.bodySmall)
        }
    }, confirmButton = {
        if (canAppend) Button(onClick = onAppend, enabled = !disabled, modifier = Modifier.testTag("append_shared_product")) { Text("加入当前对比") }
        else Button(onClick = onNew, enabled = !disabled, modifier = Modifier.testTag("analyze_shared_product")) { Text("分析商品") }
    }, dismissButton = {
        if (canAppend) TextButton(onClick = onNew, enabled = !disabled, modifier = Modifier.testTag("analyze_shared_product")) { Text("新建分析") }
        else TextButton(onClick = onDismiss) { Text("取消") }
    })
}

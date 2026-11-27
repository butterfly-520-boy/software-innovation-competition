package com.example.digitalselection.ui

import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.unit.dp

@Composable
internal fun WorkspaceSettings(
    dark: Boolean, connected: Boolean, onThemeToggle: () -> Unit, onConnection: () -> Unit,
    onJdCapture: () -> Unit, onOtherInputs: () -> Unit
) {
    Card(Modifier.fillMaxWidth().testTag("workbench_settings"), shape = MaterialTheme.shapes.large,
        colors = CardDefaults.cardColors(containerColor = MaterialTheme.colorScheme.surface)) {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(5.dp)) {
            Text("设置与导入", style = MaterialTheme.typography.titleMedium)
            Row(Modifier.fillMaxWidth().testTag("workspace_theme"), verticalAlignment = Alignment.CenterVertically) {
                Text("深色主题", Modifier.weight(1f), style = MaterialTheme.typography.bodyLarge)
                Switch(checked = dark, onCheckedChange = { onThemeToggle() })
            }
            HorizontalDivider()
            TextButton(onClick = onConnection, modifier = Modifier.fillMaxWidth()) {
                Text("资料服务", Modifier.weight(1f)); Text(if (connected) "已连接  ›" else "连接设置  ›")
            }
            TextButton(onClick = onJdCapture, modifier = Modifier.fillMaxWidth()) {
                Text("京东识别与浏览候选", Modifier.weight(1f)); Text("›")
            }
            TextButton(onClick = onOtherInputs, modifier = Modifier.fillMaxWidth()) {
                Text("链接、截图与预算", Modifier.weight(1f)); Text("›")
            }
        }
    }
}

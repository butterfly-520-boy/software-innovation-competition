package com.example.digitalselection.ui

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.*
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp

@Composable
internal fun WorkspaceSettings(
    dark: Boolean, connected: Boolean, onThemeToggle: () -> Unit, onConnection: () -> Unit,
    onJdCapture: () -> Unit, onOtherInputs: () -> Unit,
) {
    val colors = MaterialTheme.colorScheme
    Column(Modifier.testTag("workbench_settings"), verticalArrangement = Arrangement.spacedBy(13.dp)) {
        Surface(Modifier.fillMaxWidth(), color = colors.surface, shape = RoundedCornerShape(17.dp),
            border = BorderStroke(1.dp, colors.outlineVariant)) {
            Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text("资料服务", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold)
                Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                    Text(if (connected) "已连接" else "连接尚未就绪", Modifier.weight(1f),
                        color = if (connected) colors.secondary else colors.tertiary)
                    OutlinedButton(onClick = onConnection) { Text("检查连接") }
                }
            }
        }
        Surface(Modifier.fillMaxWidth(), color = colors.secondaryContainer, shape = RoundedCornerShape(17.dp)) {
            Column(Modifier.padding(15.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                Text("导入资料", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold)
                Button(onClick = onJdCapture, modifier = Modifier.fillMaxWidth(),
                    colors = ButtonDefaults.buttonColors(containerColor = colors.secondary, contentColor = colors.onSecondary)) {
                    Text("从京东带入商品")
                }
                TextButton(onClick = onOtherInputs) { Text("链接、截图与预算") }
            }
        }
        Row(Modifier.fillMaxWidth().testTag("workspace_theme").padding(horizontal = 4.dp),
            verticalAlignment = Alignment.CenterVertically) {
            Text("深色主题", Modifier.weight(1f), style = MaterialTheme.typography.bodyLarge)
            Switch(checked = dark, onCheckedChange = { onThemeToggle() })
        }
    }
}

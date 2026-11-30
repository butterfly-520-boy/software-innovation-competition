package com.example.digitalselection.ui.theme

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.LocalContentColor
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp

internal data class WorkspacePalette(
    val page: Int, val surface: Int, val title: Int, val muted: Int,
    val accent: Int, val accentPanel: Int, val tealPanel: Int, val warmPanel: Int
)


internal fun workspacePalette(dark: Boolean): WorkspacePalette = if (dark) {
    WorkspacePalette(0xff111b18.toInt(), 0xff1c2924.toInt(), 0xfff2f7f0.toInt(), 0xffb7c7be.toInt(),
        0xff79d5b6.toInt(), 0xff244b3d.toInt(), 0xff263b35.toInt(), 0xff4c3626.toInt())
} else {
    WorkspacePalette(0xfff5f1e8.toInt(), 0xfffffdf8.toInt(), 0xff18251f.toInt(), 0xff48594f.toInt(),
        0xff12664f.toInt(), 0xffd3ebdb.toInt(), 0xffdde7ef.toInt(), 0xfff8e2c9.toInt())
}

@Composable
internal fun WorkspaceBackdrop(ambient: Boolean = true, content: @Composable BoxScope.() -> Unit) {
    val color = MaterialTheme.colorScheme
    Box(Modifier.fillMaxSize().background(if (ambient) color.background else color.surfaceContainerLow)) {
        CompositionLocalProvider(LocalContentColor provides color.onBackground) { content() }
    }
}

@Composable
internal fun WorkspaceLead(title: String, caption: String, modifier: Modifier = Modifier, side: String? = null) {
    val theme = MaterialTheme.colorScheme
    Row(modifier.fillMaxWidth().padding(vertical = 5.dp),
        horizontalArrangement = Arrangement.spacedBy(14.dp), verticalAlignment = Alignment.CenterVertically) {
        Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(5.dp)) {
            Text(title, style = MaterialTheme.typography.headlineMedium, fontWeight = FontWeight.Bold, color = theme.onBackground)
            if (caption.isNotBlank()) Text(caption, style = MaterialTheme.typography.bodySmall, color = theme.onSurfaceVariant)
        }
        side?.let {
            Box(Modifier.clip(RoundedCornerShape(14.dp)).background(theme.primaryContainer).padding(12.dp)) {
                Text(it, color = theme.onPrimaryContainer, style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold)
            }
        }
    }
}

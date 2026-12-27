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
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.luminance
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp

internal data class WorkspacePalette(
    val page: Int, val surface: Int, val title: Int, val muted: Int,
    val accent: Int, val accentPanel: Int, val tealPanel: Int, val warmPanel: Int
)


internal fun workspacePalette(dark: Boolean): WorkspacePalette = if (dark) {
    WorkspacePalette(0xff101221.toInt(), 0xff181b2d.toInt(), 0xfff3f1fc.toInt(), 0xffbfc2d8.toInt(),
        0xffb1bfff.toInt(), 0xff282e5d.toInt(), 0xff153e44.toInt(), 0xff502a38.toInt())
} else {
    WorkspacePalette(0xfff6f6fb.toInt(), 0xfffefeff.toInt(), 0xff171934.toInt(), 0xff53566f.toInt(),
        0xff3745ae.toInt(), 0xffe7eaff.toInt(), 0xffdcf3ee.toInt(), 0xffffe5e7.toInt())
}

internal enum class WorkspaceAccent { Catalog, Candidates, Compare, Reviews, Tools }

internal data class AccentColors(val ink: Color, val panel: Color)

@Composable
internal fun workspaceAccent(accent: WorkspaceAccent): AccentColors {
    val theme = MaterialTheme.colorScheme
    val dark = theme.surface.luminance() < .45f
    return when (accent) {
        WorkspaceAccent.Catalog -> AccentColors(theme.primary, theme.primaryContainer)
        WorkspaceAccent.Candidates -> AccentColors(theme.tertiary, theme.tertiaryContainer)
        WorkspaceAccent.Compare -> if (dark) AccentColors(Color(0xffd2baff), Color(0xff3d285d))
            else AccentColors(Color(0xff6840a2), Color(0xfff0e6ff))
        WorkspaceAccent.Reviews -> if (dark) AccentColors(Color(0xfff2acd7), Color(0xff4b2549))
            else AccentColors(Color(0xff8b3067), Color(0xfff9e5f2))
        WorkspaceAccent.Tools -> AccentColors(theme.secondary, theme.secondaryContainer)
    }
}

@Composable
internal fun WorkspaceBackdrop(accent: WorkspaceAccent = WorkspaceAccent.Tools, content: @Composable BoxScope.() -> Unit) {
    val color = MaterialTheme.colorScheme
    val tint = workspaceAccent(accent).panel
    Box(Modifier.fillMaxSize().background(Brush.verticalGradient(0f to tint,
        .44f to color.background, 1f to color.background))) {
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

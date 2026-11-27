package com.example.digitalselection.ui.theme

import androidx.compose.foundation.Canvas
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
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp

internal data class WorkspacePalette(
    val page: Int, val surface: Int, val title: Int, val muted: Int,
    val accent: Int, val accentPanel: Int, val tealPanel: Int, val warmPanel: Int
)

internal fun workspacePalette(dark: Boolean): WorkspacePalette = if (dark) {
    WorkspacePalette(0xff121624.toInt(), 0xff1d2334.toInt(), 0xfff7f2f0.toInt(), 0xffc6c4d5.toInt(),
        0xffc5bbff.toInt(), 0xff363159.toInt(), 0xff1f3e3e.toInt(), 0xff4b3436.toInt())
} else {
    WorkspacePalette(0xfff8f6f2.toInt(), 0xfffffdfa.toInt(), 0xff202334.toInt(), 0xff58586a.toInt(),
        0xff5041b5.toInt(), 0xffece7ff.toInt(), 0xffe1f2ec.toInt(), 0xffffeadf.toInt())
}

@Composable
internal fun WorkspaceBackdrop(content: @Composable BoxScope.() -> Unit) {
    val theme = MaterialTheme.colorScheme
    Box(Modifier.fillMaxSize().background(theme.background)) {
        Canvas(Modifier.matchParentSize()) {
            drawRect(Brush.radialGradient(listOf(theme.primaryContainer.copy(alpha = .62f), Color.Transparent),
                center = Offset(size.width * .09f, size.height * .17f), radius = size.width * .85f))
            drawRect(Brush.radialGradient(listOf(theme.secondaryContainer.copy(alpha = .58f), Color.Transparent),
                center = Offset(size.width * .97f, size.height * .41f), radius = size.width * .72f))
            drawRect(Brush.radialGradient(listOf(theme.tertiaryContainer.copy(alpha = .38f), Color.Transparent),
                center = Offset(size.width * .20f, size.height * .95f), radius = size.width * .78f))
        }
        CompositionLocalProvider(LocalContentColor provides theme.onBackground) { content() }
    }
}

@Composable
internal fun WorkspaceLead(title: String, caption: String, modifier: Modifier = Modifier, side: String? = null) {
    val theme = MaterialTheme.colorScheme
    val stroke = theme.primary.copy(alpha = .23f)
    Box(modifier.fillMaxWidth().clip(RoundedCornerShape(23.dp))
        .background(Brush.linearGradient(listOf(theme.primaryContainer, theme.surface, theme.secondaryContainer)))) {
        Canvas(Modifier.matchParentSize()) {
            val center = Offset(size.width * .91f, size.height * .48f)
            for (i in 1..3) {
                drawCircle(stroke, radius = size.height * (.31f + i * .15f), center = center,
                    style = Stroke(1.dp.toPx()))
            }
        }
        Row(Modifier.padding(horizontal = 18.dp, vertical = 17.dp), verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(5.dp)) {
                Text(title, style = MaterialTheme.typography.headlineSmall, fontWeight = FontWeight.Bold, color = theme.onSurface)
                if (caption.isNotBlank()) Text(caption, style = MaterialTheme.typography.labelMedium, color = theme.onSurfaceVariant)
            }
            side?.let {
                Text(it, color = theme.primary, style = MaterialTheme.typography.headlineMedium, fontWeight = FontWeight.Bold)
            }
        }
    }
}

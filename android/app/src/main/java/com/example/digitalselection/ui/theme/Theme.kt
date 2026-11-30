package com.example.digitalselection.ui.theme

import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Shapes
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.unit.dp

private fun edition(dark: Boolean): androidx.compose.material3.ColorScheme {
    val c = workspacePalette(dark)
    val base = if (dark) darkColorScheme() else lightColorScheme()
    return base.copy(
        primary = Color(c.accent), onPrimary = if (dark) Color(0xff143f32) else Color.White,
        primaryContainer = Color(c.accentPanel), onPrimaryContainer = Color(c.title),
        secondary = if (dark) Color(0xffb3c9ee) else Color(0xff3b5387),
        secondaryContainer = Color(c.tealPanel), onSecondaryContainer = Color(c.title),
        tertiary = if (dark) Color(0xffffba7b) else Color(0xff8f4919),
        tertiaryContainer = Color(c.warmPanel), onTertiaryContainer = Color(c.title),
        background = Color(c.page), surface = Color(c.surface),
        surfaceContainerLow = if (dark) Color(0xff192520) else Color(0xfff8f5ed),
        surfaceContainer = if (dark) Color(0xff22322b) else Color(0xffefeade),
        surfaceContainerHigh = if (dark) Color(0xff35453d) else Color(0xffe2e8dc),
        surfaceVariant = if (dark) Color(0xff34483d) else Color(0xffe8ecdf),
        onBackground = Color(c.title), onSurface = Color(c.title), onSurfaceVariant = Color(c.muted),
        outlineVariant = if (dark) Color(0xff41574a) else Color(0xffd9dbcf)
    )
}

private val EditorialLight = edition(false)
private val EditorialDark = edition(true)
private val WorkspaceShapes = Shapes(small = RoundedCornerShape(10.dp), medium = RoundedCornerShape(16.dp),
    large = RoundedCornerShape(21.dp), extraLarge = RoundedCornerShape(24.dp))

@Composable
fun DigitalSelectionTheme(darkTheme: Boolean = isSystemInDarkTheme(), content: @Composable () -> Unit) {
    MaterialTheme(colorScheme = if (darkTheme) EditorialDark else EditorialLight,
        typography = Typography, shapes = WorkspaceShapes, content = content)
}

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
        primary = Color(c.accent), onPrimary = if (dark) Color(0xff2d215e) else Color.White,
        primaryContainer = Color(c.accentPanel), onPrimaryContainer = Color(c.title),
        secondary = if (dark) Color(0xff9cd9cf) else Color(0xff256b5f),
        secondaryContainer = Color(c.tealPanel), onSecondaryContainer = Color(c.title),
        tertiary = if (dark) Color(0xffffb695) else Color(0xff9a4a2f),
        tertiaryContainer = Color(c.warmPanel), onTertiaryContainer = Color(c.title),
        background = Color(c.page), surface = Color(c.surface),
        surfaceContainerLow = if (dark) Color(0xff1b2030) else Color(0xfffbf8f4),
        surfaceContainer = if (dark) Color(0xff242b3d) else Color(0xfff1eeea),
        surfaceContainerHigh = if (dark) Color(0xff30364d) else Color(0xffe9e5ee),
        surfaceVariant = if (dark) Color(0xff34394e) else Color(0xffede8ee),
        onBackground = Color(c.title), onSurface = Color(c.title), onSurfaceVariant = Color(c.muted),
        outlineVariant = if (dark) Color(0xff414961) else Color(0xffe0d9df)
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

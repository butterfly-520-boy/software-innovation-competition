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
        primary = Color(c.accent), onPrimary = if (dark) Color(0xff1b255d) else Color.White,
        primaryContainer = Color(c.accentPanel), onPrimaryContainer = Color(c.title),
        secondary = if (dark) Color(0xff84dacd) else Color(0xff096561),
        onSecondary = if (dark) Color(0xff073932) else Color.White,
        secondaryContainer = Color(c.tealPanel), onSecondaryContainer = Color(c.title),
        tertiary = if (dark) Color(0xffffb2ba) else Color(0xffa2384d),
        onTertiary = if (dark) Color(0xff531b2d) else Color.White,
        tertiaryContainer = Color(c.warmPanel), onTertiaryContainer = Color(c.title),
        background = Color(c.page), surface = Color(c.surface),
        surfaceContainerLowest = if (dark) Color(0xff0c0e1a) else Color.White,
        surfaceContainerLow = if (dark) Color(0xff16192b) else Color(0xfff0f1f9),
        surfaceContainer = if (dark) Color(0xff202338) else Color(0xffeceef8),
        surfaceContainerHigh = if (dark) Color(0xff2b2f4a) else Color(0xffe6e8f4),
        surfaceContainerHighest = if (dark) Color(0xff343956) else Color(0xffdfe2f1),
        surfaceVariant = if (dark) Color(0xff30344d) else Color(0xffe8e9f5),
        onBackground = Color(c.title), onSurface = Color(c.title), onSurfaceVariant = Color(c.muted),
        outline = if (dark) Color(0xff9a9eb9) else Color(0xff6e718b),
        outlineVariant = if (dark) Color(0xff414762) else Color(0xffd7daec)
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

package com.openvibes.pingbuddy.ui

import androidx.compose.material3.LocalContentColor
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Typography
import androidx.compose.material3.darkColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.em
import androidx.compose.ui.unit.sp

/** The web app's own colours (`web/app/style.css`): tangerine on near-black, dark only. */
object Skin {
    val ground = Color(0xFF0E0C0B)
    val panel = Color(0xFF151210)
    val raised = Color(0xFF1C1815)
    val line = Color(0xFF26211D)
    val edge = Color(0xFF3A322C)
    val text = Color(0xFFF3EEE9)
    val muted = Color(0xFF9C948C)
    val accent = Color(0xFFFF8A3D)
    val onAccent = Color(0xFF1A0F07)
    val ok = Color(0xFF2DD4BF)
    val warn = Color(0xFFFFC24B)
    val bad = Color(0xFFFF5D5D)

    /** Grounds and edges of the coloured chips and cards. */
    val okGround = Color(0xFF0F1D1B)
    val okEdge = Color(0xFF1C4D47)
    val badGround = Color(0xFF1F1111)
    val badEdge = Color(0xFF5A2424)
    val warnGround = Color(0xFF1D170B)
    val warnEdge = Color(0xFF5C4417)
    val liveGround = Color(0xFF20140C)
    val liveEdge = Color(0xFF6A3818)
    val askGround = Color(0xFF17130C)
}

object Type {
    private const val NUMBERS = "tnum"
    val body = TextStyle(fontWeight = FontWeight.W400, fontSize = 15.sp, lineHeight = 22.sp, letterSpacing = 0.em, fontFeatureSettings = NUMBERS)
    val strong = body.copy(fontWeight = FontWeight.W600)
    val title = body.copy(fontWeight = FontWeight.W700, fontSize = 22.sp, lineHeight = 28.sp, letterSpacing = (-0.02).em)
    val heading = body.copy(fontWeight = FontWeight.W700, fontSize = 18.sp, lineHeight = 24.sp, letterSpacing = (-0.01).em)
    val small = body.copy(fontSize = 13.5.sp, lineHeight = 19.sp)
    val label = small.copy(fontWeight = FontWeight.W600)
    val tiny = body.copy(fontWeight = FontWeight.W600, fontSize = 12.sp, lineHeight = 15.sp)
    val mono = TextStyle(fontFamily = FontFamily.Monospace, fontSize = 12.5.sp, lineHeight = 18.sp, letterSpacing = 0.em)
}

@Composable
fun PingBuddyTheme(content: @Composable () -> Unit) {
    val colors = darkColorScheme(
        primary = Skin.accent, onPrimary = Skin.onAccent, primaryContainer = Skin.raised, onPrimaryContainer = Skin.text, secondary = Skin.muted, onSecondary = Skin.ground,
        secondaryContainer = Skin.raised, onSecondaryContainer = Skin.text, tertiary = Skin.accent, onTertiary = Skin.onAccent, tertiaryContainer = Skin.raised, onTertiaryContainer = Skin.text,
        background = Skin.ground, onBackground = Skin.text, surface = Skin.ground, onSurface = Skin.text, onSurfaceVariant = Skin.muted, surfaceVariant = Skin.raised,
        surfaceContainerLowest = Skin.ground, surfaceContainerLow = Skin.panel, surfaceContainer = Skin.panel, surfaceContainerHigh = Skin.panel, surfaceContainerHighest = Skin.raised,
        outline = Skin.muted, outlineVariant = Skin.line, error = Skin.bad, onError = Skin.ground, inverseSurface = Skin.text, inverseOnSurface = Skin.ground, inversePrimary = Skin.accent,
    )
    val type = Typography(bodyLarge = Type.body, bodyMedium = Type.body, bodySmall = Type.small, labelLarge = Type.strong, labelMedium = Type.label, titleLarge = Type.heading, titleMedium = Type.strong)
    MaterialTheme(colorScheme = colors, typography = type) { CompositionLocalProvider(LocalContentColor provides Skin.text, content = content) }
}

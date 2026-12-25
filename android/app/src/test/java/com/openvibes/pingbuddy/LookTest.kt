package com.openvibes.pingbuddy

import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.luminance
import com.openvibes.pingbuddy.ui.Skin
import org.junit.Assert.assertTrue
import org.junit.Test

class LookTest {
    private fun contrast(a: Color, b: Color): Double {
        val (dark, light) = listOf(a.luminance(), b.luminance()).sorted()
        return (light + 0.05) / (dark + 0.05)
    }

    @Test fun `every word can be read on every ground it stands on`() {
        val grounds = listOf(Skin.ground, Skin.panel, Skin.raised)
        val pairs = listOf(Skin.text, Skin.muted, Skin.accent, Skin.bad, Skin.ok, Skin.warn).flatMap { ink -> grounds.map { ink to it } } + listOf(
            Skin.ok to Skin.okGround, Skin.bad to Skin.badGround, Skin.warn to Skin.warnGround, Skin.accent to Skin.liveGround, Skin.text to Skin.liveGround,
            Skin.text to Skin.askGround, Skin.muted to Skin.askGround, Skin.onAccent to Skin.accent, Skin.ground to Skin.warn,
        )
        for ((ink, ground) in pairs) assertTrue("$ink on $ground: ${contrast(ink, ground)}", contrast(ink, ground) >= 4.5)
    }
}

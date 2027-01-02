package com.openvibes.pingbuddy.ui

import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.graphics.vector.PathParser
import androidx.compose.ui.unit.dp

/** Drawn for this app, in the line of its icon; a few shapes from Lucide (ISC, assets/licenses). */
object Icons {
    val Today by icon(circle(12.0, 13.0, 7.5) + "M12 9v4l2.8 2M3.5 7a4 4 0 0 1 4-3.5M20.5 7a4 4 0 0 0-4-3.5")
    val Agents by icon("M12 4.5c-4.7 0-8 3-8 7 0 2.2 1 4 2.7 5.3L5.5 20l4-1.9c.8.2 1.6.3 2.5.3 4.7 0 8-3 8-6.9s-3.3-7-8-7zM9 11.5h.01M12 11.5h.01M15 11.5h.01")
    val Tasks by icon("M9.5 6H20M9.5 12H20M9.5 18H20M3.5 6l1.2 1.2L7 4.9M3.5 12l1.2 1.2L7 10.9M3.5 18l1.2 1.2L7 16.9")
    val Runs by icon("M4 12a8 8 0 1 0 2.5-5.8M4 4.5v4h4M12 8v4l3 2")
    val Close by icon("M6 6l12 12M18 6L6 18")
    val Add by icon("M12 5v14M5 12h14")
    val Left by icon("M15 5l-7 7 7 7")
    val Right by icon("M9 5l7 7-7 7")
    val Down by icon("M6 9l6 6 6-6")
    val Up by icon("M6 15l6-6 6 6")
    val Pause by icon("M9 6v12M15 6v12", 2.2f)
    val Copy by icon("M9 9h10v11H9zM15 9V5H5v11h4")
    val Bin by icon("M5 7h14M10 7V4.5h4V7M7 7l1 12.5h8L17 7M10.5 10.5v5.5M13.5 10.5v5.5")
    val Search by icon(circle(11.0, 11.0, 6.5) + "M20 20l-4.2-4.2")
    val Key by icon(circle(8.5, 14.5, 4.0) + "M11.5 11.5L20 3M17 6l2.5 2.5M14.5 8.5l2.5 2.5")
    val Eye by icon("M2.5 12S6 6 12 6s9.5 6 9.5 6-3.5 6-9.5 6-9.5-6-9.5-6z" + circle(12.0, 12.0, 2.5))
    val EyeOff by icon("M3 3l18 18M10.6 10.6a2.5 2.5 0 0 0 2.8 2.8M9.9 6.2A9.8 9.8 0 0 1 12 6c6 0 9.5 6 9.5 6a16.8 16.8 0 0 1-3.2 3.8M6.6 6.6C4.1 8.3 2.5 12 2.5 12S6 18 12 18c1.5 0 2.9-.3 4.1-.9")

    private fun circle(x: Double, y: Double, r: Double) = "M${x - r} ${y}a$r $r 0 1 0 ${2 * r} 0a$r $r 0 1 0 ${-2 * r} 0z"

    private fun icon(d: String, width: Float = 1.8f) = lazy(LazyThreadSafetyMode.NONE) {
        ImageVector.Builder(defaultWidth = 24.dp, defaultHeight = 24.dp, viewportWidth = 24f, viewportHeight = 24f)
            .addPath(
                pathData = PathParser().parsePathString(d).toNodes(), stroke = SolidColor(Color.Black), strokeLineWidth = width,
                strokeLineCap = StrokeCap.Round, strokeLineJoin = StrokeJoin.Round,
            )
            .build()
    }
}

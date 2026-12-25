package dev.phonelink.companion.ui.components

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.size
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.drawscope.translate
import androidx.compose.ui.unit.Dp

private val OceanDeep = Color(0xFF0C4A6E)
private val OceanMid = Color(0xFF0284C7)
private val OceanCyan = Color(0xFF22D3EE)
private val OceanArc = Color(0xFFBAE6FD)

@Composable
fun PhoneLinkLogo(
    size: Dp,
    modifier: Modifier = Modifier,
    cornerRadiusFraction: Float = 0.22f,
) {
    Canvas(modifier = modifier.size(size)) {
        val side = minOf(this.size.width, this.size.height)
        val s = side / 100f
        val offsetX = (this.size.width - side) / 2f
        val offsetY = (this.size.height - side) / 2f

        translate(left = offsetX, top = offsetY) {
            val bgRadius = CornerRadius(100f * cornerRadiusFraction * s, 100f * cornerRadiusFraction * s)
            drawRoundRect(
                brush = Brush.linearGradient(
                    0f to OceanDeep,
                    0.55f to OceanMid,
                    1f to OceanCyan,
                    start = Offset.Zero,
                    end = Offset(100f * s, 100f * s),
                ),
                topLeft = Offset.Zero,
                size = Size(100f * s, 100f * s),
                cornerRadius = bgRadius,
            )

            // Laptop screen
            drawRoundRect(
                color = Color.White,
                topLeft = Offset(17f * s, 25f * s),
                size = Size(50f * s, 34f * s),
                cornerRadius = CornerRadius(5.5f * s, 5.5f * s),
                style = Stroke(width = 5.5f * s),
            )

            // Laptop base
            drawLine(
                color = Color.White,
                start = Offset(12f * s, 65f * s),
                end = Offset(56f * s, 65f * s),
                strokeWidth = 5.5f * s,
                cap = StrokeCap.Round,
            )

            // Sync arc: M35 42c6-9 18-9 24-1
            val syncArc = Path().apply {
                moveTo(35f * s, 42f * s)
                cubicTo(
                    41f * s,
                    33f * s,
                    53f * s,
                    33f * s,
                    59f * s,
                    41f * s,
                )
            }
            drawPath(
                path = syncArc,
                color = OceanArc,
                style = Stroke(width = 4.5f * s, cap = StrokeCap.Round),
            )

            // Sync dot
            drawCircle(
                color = OceanArc,
                radius = 2.8f * s,
                center = Offset(35f * s, 42f * s),
            )

            // Overlapping phone
            drawRoundRect(
                color = OceanDeep,
                topLeft = Offset(57f * s, 38f * s),
                size = Size(26f * s, 42f * s),
                cornerRadius = CornerRadius(6f * s, 6f * s),
            )
            drawRoundRect(
                color = Color.White,
                topLeft = Offset(57f * s, 38f * s),
                size = Size(26f * s, 42f * s),
                cornerRadius = CornerRadius(6f * s, 6f * s),
                style = Stroke(width = 5.5f * s),
            )

            // Phone home bar
            drawLine(
                color = OceanArc,
                start = Offset(67f * s, 72f * s),
                end = Offset(73f * s, 72f * s),
                strokeWidth = 4f * s,
                cap = StrokeCap.Round,
            )
        }
    }
}

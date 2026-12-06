package com.bajutsu.showcase.compose

import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.tween
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Button
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.IntOffset
import androidx.compose.ui.unit.dp
import kotlin.math.roundToInt

// BE-0550: the motion screen (SPEC §5.4), reached only under the SHOWCASE_MOTION launch env. One
// node, `motion.ticker`, slides back and forth for as long as the screen is up and never touches the
// tap target, so a whole-screen settle never sees two equal reads while the target's own
// neighborhood stays still. The slide changes the node's real layout bounds (an `offset` lambda, not
// a draw-time transform), because the accessibility tree reports layout bounds. The ticker sits
// below the button, far from its frame, so it never overlaps the target.
@Composable
fun MotionScreen() {
    var taps by remember { mutableIntStateOf(0) }
    val slide by rememberInfiniteTransition(label = "motion").animateFloat(
        initialValue = 0f,
        targetValue = 200f,
        animationSpec = infiniteRepeatable(tween(1500, easing = LinearEasing), RepeatMode.Reverse),
        label = "ticker",
    )

    Column(
        modifier = Modifier
            .fillMaxSize()
            .padding(16.dp)
            .enableTestTagsAsResourceId(),
    ) {
        Button(onClick = { taps += 1 }, modifier = Modifier.aid("motion.target")) { Text("Tap") }
        Text("Taps: $taps", Modifier.padding(top = 8.dp).aid("motion.count").stateValue(taps.toString()))
        Box(Modifier.padding(top = 160.dp)) {
            Text(
                "●",
                Modifier
                    .offset { IntOffset(slide.roundToInt(), 0) }
                    .aid("motion.ticker"),
            )
        }
    }
}

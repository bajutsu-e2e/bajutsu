package com.bajutsu.showcase.compose

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Button
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.runtime.withFrameMillis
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
    var slide by remember { mutableFloatStateOf(0f) }
    var sweeps by remember { mutableIntStateOf(0) }
    // `withFrameMillis` is the plain frame clock, which `animator_duration_scale` does not scale; a
    // `tween` would stand still under the lane's `disable-animations` and silently void the fixture.
    LaunchedEffect(Unit) {
        var dx = 8f
        while (true) {
            withFrameMillis { }
            slide = (slide + dx).coerceIn(0f, 200f)
            if (slide <= 0f || slide >= 200f) {
                dx = -dx
                sweeps += 1
            }
        }
    }

    Column(
        modifier = Modifier
            .fillMaxSize()
            .padding(16.dp)
            .enableTestTagsAsResourceId(),
    ) {
        Button(onClick = { taps += 1 }, modifier = Modifier.aid("motion.target")) { Text("Tap") }
        Text("Taps: $taps", Modifier.padding(top = 8.dp).aid("motion.count").stateValue(taps.toString()))
        // Counts the ticker's end-to-end sweeps, so a scenario can prove the motion happened. The
        // mirrored value saturates at 2 so a `wait` for it is a latch, not a race against a counter
        // that has already climbed past the number the step is looking for.
        Text("Sweeps: $sweeps", Modifier.aid("motion.sweeps").stateValue(sweeps.coerceAtMost(2).toString()))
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

package com.bajutsu.showcase.compose

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.material3.Button
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.runtime.withFrameMillis
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.unit.dp
import kotlin.math.abs
import kotlinx.coroutines.delay

// BE-0562: the repeating screens (SPEC §5.4), reached only under SHOWCASE_CYCLE=<kind>. Each holds
// one moving region and is driven by `delay` or the frame clock, neither of which
// `animator_duration_scale` scales, so the lane's `disable-animations` cannot freeze it.
@Composable
fun CycleScreen(kind: String) {
    Column(
        modifier = Modifier
            .fillMaxSize()
            .padding(16.dp)
            .enableTestTagsAsResourceId(),
        verticalArrangement = Arrangement.spacedBy(24.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
    ) {
        Text("Cycle: $kind", Modifier.aid("cycle.title"))
        when (kind) {
            "blink" -> BlinkingBanner()
            "pulse" -> PulsingButton()
            "progress" -> FillingBar()
            else -> FadingButton()
        }
    }
}

// Switches on and off once a second without a fade, over about a tenth of the screen.
@Composable
private fun BlinkingBanner() {
    var on by remember { mutableStateOf(true) }
    LaunchedEffect(Unit) {
        while (true) {
            delay(500)
            on = !on
        }
    }
    Box(
        Modifier
            .fillMaxWidth()
            .height(90.dp)
            .background(if (on) Color(0xFFFF9800) else Color.Transparent)
            .aid("cycle.banner")
            .stateValue(if (on) "on" else "off"),
        contentAlignment = Alignment.Center,
    ) {
        Text("Service notice")
    }
}

// Four fixed opacity levels, a quarter second each.
@Composable
private fun PulsingButton() {
    val levels = floatArrayOf(1f, 0.75f, 0.5f, 0.25f)
    var index by remember { mutableIntStateOf(0) }
    LaunchedEffect(Unit) {
        while (true) {
            delay(250)
            index = (index + 1) % levels.size
        }
    }
    CycleButton(levels[index])
}

// Fades without steps, for measurement alone.
@Composable
private fun FadingButton() {
    var level by remember { mutableFloatStateOf(1f) }
    LaunchedEffect(Unit) {
        while (true) {
            withFrameMillis { now -> level = 0.25f + 0.75f * abs(now % 2000 / 1000f - 1f) }
        }
    }
    CycleButton(level)
}

@Composable
private fun CycleButton(level: Float) {
    Button(onClick = {}, modifier = Modifier.size(280.dp, 90.dp).alpha(level).aid("cycle.button")) {
        Text("Continue")
    }
}

// Fills over eight seconds once started, then rests. Tall, so each capture of a filling bar differs
// from the last by more than the quiet area, and mirrored in thousandths, so each tree read differs
// too: neither wait's still-screen rule can close early.
@Composable
private fun FillingBar() {
    var runs by remember { mutableIntStateOf(0) }
    var fraction by remember { mutableFloatStateOf(0f) }
    LaunchedEffect(runs) {
        if (runs == 0) return@LaunchedEffect
        var start = -1L
        fraction = 0f
        while (fraction < 1f) {
            withFrameMillis { now ->
                if (start < 0) start = now
                fraction = ((now - start) / 8000f).coerceAtMost(1f)
            }
        }
    }
    Button(onClick = { runs += 1 }, modifier = Modifier.aid("cycle.start")) { Text("Start") }
    Box(
        Modifier
            .fillMaxWidth()
            .height(240.dp)
            .background(Color(0x33888888))
            .aid("cycle.progress")
            .stateValue((fraction * 1000).toInt().toString()),
    ) {
        Box(Modifier.fillMaxHeight().fillMaxWidth(fraction).background(Color(0xFF4CAF50)))
    }
}

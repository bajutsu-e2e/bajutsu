package dev.bajutsu.android.server

import dev.bajutsu.android.server.PressAndHold.Phase
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class PressAndHoldTest {
    private val log = mutableListOf<String>()

    private fun press(
        durationMs: Long,
        rejected: Phase? = null,
    ): Boolean =
        PressAndHold.inject(
            durationMs,
            now = { 1_000L },
            sleep = { log.add("sleep $it") },
            send = { phase, downTime, eventTime ->
                log.add("$phase $downTime $eventTime")
                phase != rejected
            },
        )

    @Test
    fun contactStaysDownForDuration() {
        assertTrue(press(500))
        assertEquals(listOf("DOWN 1000 1000", "sleep 500", "UP 1000 1500"), log)
    }

    @Test
    fun aNegativeDurationLiftsAtOnce() {
        assertTrue(press(-1))
        assertEquals(listOf("DOWN 1000 1000", "sleep 0", "UP 1000 1000"), log)
    }

    @Test
    fun aRejectedPressHoldsNothing() {
        assertFalse(press(500, rejected = Phase.DOWN))
        assertEquals(listOf("DOWN 1000 1000"), log)
    }

    @Test
    fun aRejectedLiftCancelsTheContact() {
        assertFalse(press(500, rejected = Phase.UP))
        assertEquals(listOf("DOWN 1000 1000", "sleep 500", "UP 1000 1500", "CANCEL 1000 1500"), log)
    }
}

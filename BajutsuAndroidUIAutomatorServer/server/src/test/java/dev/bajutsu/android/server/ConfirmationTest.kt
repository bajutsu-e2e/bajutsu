package dev.bajutsu.android.server

import org.junit.Assert.assertEquals
import org.junit.Test

class ConfirmationTest {
    private val confirmed = mapOf("X-Bajutsu-Act-Publish" to "101")

    @Test
    fun onlyALaterEventConfirms() {
        assertEquals(confirmed, publishHeaders(published = 101L, injectedAt = 100L))
        assertEquals(emptyMap<String, String>(), publishHeaders(published = 100L, injectedAt = 100L))
        assertEquals(emptyMap<String, String>(), publishHeaders(published = 99L, injectedAt = 100L))
    }

    @Test
    fun keysNeedsTextAndIdle() {
        assertEquals(confirmed, keysHeaders(idleTimedOut = false, typed = true, changed = 101L, lastKeyDown = 100L))
        assertEquals(emptyMap<String, String>(), keysHeaders(true, true, 101L, 100L))
        assertEquals(emptyMap<String, String>(), keysHeaders(false, false, 101L, 100L))
        assertEquals(emptyMap<String, String>(), keysHeaders(false, true, 100L, 100L))
    }
}

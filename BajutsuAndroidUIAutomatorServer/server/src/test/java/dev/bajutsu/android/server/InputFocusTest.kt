package dev.bajutsu.android.server

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class InputFocusTest {
    @Test
    fun aFocusedEditableNodeTakesText() {
        assertTrue(InputFocus.holdsTextEntry(editable = true, focused = true))
    }

    @Test
    fun aPreviousFieldTheCacheStillNamesDoesNot() {
        assertFalse(InputFocus.holdsTextEntry(editable = true, focused = false))
    }

    @Test
    fun aFocusedNodeThatIsNotEditableDoesNot() {
        assertFalse(InputFocus.holdsTextEntry(editable = false, focused = true))
    }
}

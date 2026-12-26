package dev.bajutsu.android.server

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class InputFocusTest {
    @Test
    fun focusedEditableNodeTakesText() {
        assertTrue(InputFocus.holdsTextEntry(editable = true, focused = true))
    }

    @Test
    fun unfocusedPreviousFieldDoesNot() {
        assertFalse(InputFocus.holdsTextEntry(editable = true, focused = false))
    }

    @Test
    fun focusedNonEditableDoesNot() {
        assertFalse(InputFocus.holdsTextEntry(editable = false, focused = true))
    }
}

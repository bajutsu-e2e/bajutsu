package dev.bajutsu.android.server

import org.junit.Assert.assertEquals
import org.junit.Test

class TextInsertionTest {
    @Test
    fun insertsAtTheCaret() {
        assertEquals(TextInsertion("abXcd", 3), insertAtSelection("abcd", 2, 2, "X"))
    }

    @Test
    fun replacesEitherWaySelection() {
        assertEquals(TextInsertion("aXd", 2), insertAtSelection("abcd", 1, 3, "X"))
        assertEquals(TextInsertion("aXd", 2), insertAtSelection("abcd", 3, 1, "X"))
    }

    @Test
    fun appendsWithoutSelection() {
        assertEquals(TextInsertion("abX", 3), insertAtSelection("ab", -1, -1, "X"))
        assertEquals(TextInsertion("abX", 3), insertAtSelection("ab", 9, 9, "X"))
        assertEquals(TextInsertion("X", 1), insertAtSelection("", -1, -1, "X"))
    }

    @Test
    fun unknownEndCollapses() {
        assertEquals(TextInsertion("aXb", 2), insertAtSelection("ab", 1, -1, "X"))
    }
}

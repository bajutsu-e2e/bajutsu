package dev.bajutsu.android.server

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class XmlTextTest {
    @Test
    fun nullIsEmpty() {
        assertEquals("", XmlText.safe(null))
    }

    @Test
    fun ordinaryTextIsKept() {
        val text = "Tap \u3042\t\n\r\u0085\uE000\uFFFD"
        assertEquals(text, XmlText.safe(text))
    }

    @Test
    fun aSurrogatePairIsKept() {
        assertEquals("a\uD83D\uDE00b", XmlText.safe("a\uD83D\uDE00b"))
    }

    @Test
    fun aHalfEmojiLosesOnlyTheHalf() {
        assertEquals("ab.", XmlText.safe("ab\uD83D\uDE00".take(3)))
    }

    @Test
    fun loneSurrogatesAreReplaced() {
        assertEquals(".a", XmlText.safe("\uDE00a"))
        assertEquals("..", XmlText.safe("\uDE00\uD83D"))
        assertEquals(".\uD83D\uDE00", XmlText.safe("\uD83D\uD83D\uDE00"))
    }

    @Test
    fun nulAndNoncharactersAreReplaced() {
        assertEquals("a.b.c.", XmlText.safe("a\u0000b\uFFFEc\uFFFF"))
    }

    @Test
    fun rawAndReplacedTextMatch() {
        assertTrue(XmlText.sameText(listOf("ab\uD83D", "x"), listOf("ab.", "x")))
        assertTrue(XmlText.sameText(listOf("a\u0000"), listOf("a\u0000")))
        assertFalse(XmlText.sameText(listOf("ab\uD83D"), listOf("abc")))
    }

    @Test
    fun theDumpersRangesAreReplaced() {
        assertEquals("......", XmlText.safe("\u0001\u000B\u001F\u007F\u009F\uFDD0"))
    }
}

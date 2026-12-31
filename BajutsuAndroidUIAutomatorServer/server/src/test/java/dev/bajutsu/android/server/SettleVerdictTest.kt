package dev.bajutsu.android.server

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class SettleVerdictTest {
    private fun nodes(
        text: String,
        bounds: String = "[0,0][1,1]",
    ) = DumpedNodes(listOf("$text $bounds"), listOf(Place(1, listOf("app", "View", "id"), "", bounds)))

    @Test
    fun changingTextIsSteady() {
        assertFalse(DumpedNodes.sameAttributes(nodes("1"), nodes("2")))
        assertTrue(DumpedNodes.samePlaces(nodes("1"), nodes("2")))
        assertTrue(DumpedNodes.sameAttributes(nodes("1"), nodes("1")))
        assertFalse(DumpedNodes.samePlaces(nodes("1"), nodes("1", "[0,0][2,2]")))
    }

    @Test
    fun unparsedDumpAgreesWithNone() {
        assertFalse(DumpedNodes.sameAttributes(null, null))
        assertFalse(DumpedNodes.samePlaces(null, null))
        assertFalse(DumpedNodes.sameAttributes(nodes("1"), null))
        assertFalse(DumpedNodes.samePlaces(null, nodes("1")))
    }

    @Test
    fun onlyUnsettledPairsNameMoves() {
        val before = nodes("1")
        val after = nodes("1", "[0,0][2,2]")
        assertEquals(listOf(Frame(0, 0, 1, 1), Frame(0, 0, 2, 2)), movedFrames(false, before, after))
        assertNull(movedFrames(true, before, after))
        assertNull(movedFrames(false, null, after))
        assertNull(movedFrames(false, before, null))
    }

    @Test
    fun headersCarryTheVerdict() {
        val xml = ByteArray(0)
        assertEquals(mapOf("X-Bajutsu-Settled" to "true"), HierarchySettle(xml, true, null).headers())
        assertEquals(mapOf("X-Bajutsu-Settled" to "false"), HierarchySettle(xml, false, null).headers())
        assertEquals(
            mapOf("X-Bajutsu-Settled" to "false", "X-Bajutsu-Unsettled-Frames" to "0,0,1,1"),
            HierarchySettle(xml, false, listOf(Frame(0, 0, 1, 1))).headers(),
        )
    }
}

package dev.bajutsu.android.server

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class UnsettledFramesTest {
    private fun place(id: String, bounds: String, depth: Int = 2, desc: String = "") =
        Place(depth, listOf("app", "android.widget.TextView", id), desc, bounds)

    private val target = place("target", "[0,100][200,200]")

    @Test
    fun aMovedNodeNamesItsOldAndNewRectangle() {
        val before = listOf(target, place("ticker", "[300,0][400,50]"))
        val after = listOf(target, place("ticker", "[300,10][400,60]"))
        assertEquals(
            listOf(Frame(300, 0, 400, 50), Frame(300, 10, 400, 60)),
            UnsettledFrames.between(before, after),
        )
        assertEquals("300,0,400,50;300,10,400,60", UnsettledFrames.header(UnsettledFrames.between(before, after)!!))
    }

    @Test
    fun aDescriptionChangingInPlaceNamesItsRectangleOnce() {
        val before = listOf(target, place("ticker", "[300,0][400,50]", desc = "1"))
        val after = listOf(target, place("ticker", "[300,0][400,50]", desc = "2"))
        assertEquals(listOf(Frame(300, 0, 400, 50)), UnsettledFrames.between(before, after))
    }

    @Test
    fun aChangedNodeCountNamesNothing() {
        assertNull(UnsettledFrames.between(listOf(target), listOf(target, place("new", "[0,0][1,1]"))))
    }

    @Test
    fun aChangedIdentityOrDepthNamesNothing() {
        assertNull(UnsettledFrames.between(listOf(place("a", "[0,0][1,1]")), listOf(place("b", "[0,0][1,1]"))))
        assertNull(
            UnsettledFrames.between(listOf(place("a", "[0,0][1,1]")), listOf(place("a", "[0,0][1,1]", depth = 3))),
        )
    }

    @Test
    fun unparseableBoundsOnAChangedNodeNameNothing() {
        assertNull(UnsettledFrames.between(listOf(place("a", "[0,0][1,1]")), listOf(place("a", "garbled"))))
        assertNull(
            UnsettledFrames.between(listOf(place("a", "[0,0][1,1]")), listOf(place("a", "[0,0][1,99999999999]"))),
        )
    }

    @Test
    fun moreThanTheCapNamesNothing() {
        val n = UnsettledFrames.MAX_FRAMES / 2
        val before = (0..n).map { place("n$it", "[0,$it][10,${it + 10}]") }
        val after = (0..n).map { place("n$it", "[0,${it + 1000}][10,${it + 1010}]") }
        assertNull(UnsettledFrames.between(before, after))
        assertEquals(UnsettledFrames.MAX_FRAMES, UnsettledFrames.between(before.drop(1), after.drop(1))?.size)
    }

    @Test
    fun anUnchangedPairNamesNothing() {
        assertNull(UnsettledFrames.between(listOf(target), listOf(target)))
    }
}

package dev.bajutsu.android.server

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertSame
import org.junit.Assert.fail
import org.junit.Test
import java.io.IOException

class BestEffortTest {
    @Test
    fun aSuccessfulReadIsReturned() {
        assertEquals("tree", BestEffort.orNull({ fail("nothing failed") }) { "tree" })
    }

    @Test
    fun aThrowingReadReportsWhy() {
        for (cause in listOf(IOException("pipe"), IllegalStateException("not connected"))) {
            var reported: Exception? = null
            assertNull(BestEffort.orNull<String>({ reported = it }) { throw cause })
            assertSame(cause, reported)
        }
    }
}

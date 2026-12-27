package dev.bajutsu.android.server

import java.io.IOException
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertSame
import org.junit.Assert.fail
import org.junit.Test

class BestEffortTest {
    @Test
    fun theResultOfAReadThatSucceedsIsReturned() {
        assertEquals("tree", BestEffort.orNull({ fail("nothing failed") }) { "tree" })
    }

    @Test
    fun aReadThatThrowsIsNullAndReportsWhy() {
        for (cause in listOf(IOException("pipe"), IllegalStateException("not connected"))) {
            var reported: Exception? = null
            assertNull(BestEffort.orNull<String>({ reported = it }) { throw cause })
            assertSame(cause, reported)
        }
    }
}

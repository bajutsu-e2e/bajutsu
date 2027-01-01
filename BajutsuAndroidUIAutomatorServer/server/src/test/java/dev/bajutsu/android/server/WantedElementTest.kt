package dev.bajutsu.android.server

import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.ByteArrayOutputStream

class WantedElementTest {
    private val full = "index=1&count=2&rid=a%3Aid%2Fok&desc=&text=Save+all&cls=android.widget.Button"

    private fun request(query: String) = Request("POST", "/act?$query", null, "")

    private fun refusalOf(block: () -> Unit): String {
        val refusal = assertThrows(Refusal::class.java) { block() }
        val out = ByteArrayOutputStream()
        refusal.answer.writeTo(out, "token", null)
        return out.toString("UTF-8")
    }

    @Test
    fun identityKeepsFieldOrder() {
        assertEquals(
            listOf("a:id/ok", "", "Save all", "android.widget.Button"),
            wantedElement(request(full)).identity,
        )
    }

    @Test
    fun aMissingFieldIsRefused() {
        for (name in listOf("index", "count")) {
            val query = full.replace("$name=", "no$name=")
            assertTrue(refusalOf { wantedElement(request(query)) }.endsWith("no usable $name\n"))
        }
        for ((name, _) in IDENTITY_FIELDS) {
            val query = full.replace("&$name=", "&no$name=")
            assertTrue(refusalOf { wantedElement(request(query)) }.endsWith("\nno $name\n"))
        }
    }

    @Test
    fun ordinalPicksTheMatch() {
        assertEquals("second", wantedElement(request(full)).boundsIn(listOf("first", "second")))
    }

    @Test
    fun changedMatchesAreStale() {
        val changed = refusalOf { wantedElement(request(full)).boundsIn(listOf("only")) }
        assertTrue(changed.startsWith("HTTP/1.1 409 Conflict\r\n"))
        assertTrue(changed.endsWith("stale: 1 of 2\n"))
        val outOfRange = full.replace("index=1", "index=2")
        assertTrue(
            refusalOf { wantedElement(request(outOfRange)).boundsIn(listOf("a", "b")) }.endsWith("stale: 2 of 2\n"),
        )
    }
}

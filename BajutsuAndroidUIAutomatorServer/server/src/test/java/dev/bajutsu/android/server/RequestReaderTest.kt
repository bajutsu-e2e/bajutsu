package dev.bajutsu.android.server

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.ByteArrayInputStream
import java.io.IOException
import java.io.InputStream

private const val CRLF = "\r\n"

class RequestReaderTest {
    private val warnings = mutableListOf<String>()

    private fun request(
        target: String,
        body: String = "",
        extra: String = "",
    ): String = "POST $target HTTP/1.1${CRLF}${extra}Content-Length: ${body.toByteArray().size}${CRLF}${CRLF}$body"

    private fun next(
        input: InputStream,
        started: Started = Started(),
    ) = RequestReader.next(input, started) { warnings.add(it) }

    @Test
    fun multiByteBodyKeepsNextRequest() {
        val body = "日本語のテキスト 👍"
        val input =
            ByteArrayInputStream(
                (request("/type", body) + request("/keys", "next")).toByteArray(),
            ).buffered()

        assertEquals(body, next(input)?.body)

        val second = next(input)
        assertEquals("POST", second?.method)
        assertEquals("/keys", second?.target)
        assertEquals("next", second?.body)
        assertNull(next(input))
    }

    @Test
    fun trickledBodyIsDecodedWhole() {
        val body = "é€𝄞"
        val bytes = request("/type", body).toByteArray()
        val trickle =
            object : ByteArrayInputStream(bytes) {
                override fun read(
                    b: ByteArray,
                    off: Int,
                    len: Int,
                ) = super.read(b, off, minOf(len, 1))
            }

        assertEquals(body, next(trickle)?.body)
    }

    @Test
    fun theAuthorizationHeaderIsKept() {
        val bytes = request("/source", extra = "Authorization: Scheme abc\r\n").toByteArray()

        assertEquals("Scheme abc", next(ByteArrayInputStream(bytes))?.authorization)
    }

    @Test
    fun aPeerGoneMidBodyServesNothing() {
        val bytes = "POST /type HTTP/1.1${CRLF}Content-Length: 10${CRLF}${CRLF}abc".toByteArray()

        assertNull(next(ByteArrayInputStream(bytes)))
        assertEquals(1, warnings.size)
    }

    @Test
    fun anOversizedBodyIsRefusedUnread() {
        val length = RequestReader.MAX_BODY_BYTES + 1
        val bytes = "POST /type HTTP/1.1${CRLF}Content-Length: $length${CRLF}$CRLF".toByteArray()

        assertEquals("", next(ByteArrayInputStream(bytes))?.target)
        assertEquals(1, warnings.size)
    }

    @Test
    fun unreadableLengthIsRefused() {
        for (length in listOf("9999999999", "abc", "-5")) {
            val bytes = "POST /type HTTP/1.1${CRLF}Content-Length: $length${CRLF}${CRLF}body".toByteArray()

            assertEquals(length, "", next(ByteArrayInputStream(bytes))?.target)
        }
        assertEquals(3, warnings.size)
    }

    @Test
    fun aLineThatNeverEndsIsCutOff() {
        val bytes = "X".repeat(RequestReader.MAX_LINE_BYTES + 1).toByteArray()

        assertThrows(IOException::class.java) { next(ByteArrayInputStream(bytes)) }
    }

    @Test
    fun startedMarksOnlyARealRequest() {
        val idle = Started()
        assertNull(next(ByteArrayInputStream(ByteArray(0)), idle))
        assertFalse(idle.value)

        val malformed = Started()
        assertEquals("", next(ByteArrayInputStream("garbage\r\n".toByteArray()), malformed)?.target)
        assertTrue(malformed.value)
    }
}

package dev.bajutsu.android.server

import org.junit.Assert.assertEquals
import org.junit.Test
import java.io.ByteArrayOutputStream

class AnswerTest {
    private fun written(
        answer: Answer,
        nonce: String? = null,
    ): String {
        val out = ByteArrayOutputStream()
        answer.writeTo(out, "token", nonce)
        return out.toString("UTF-8")
    }

    // The reply as it goes on the wire: header lines, a blank line, then the body.
    private fun wire(
        body: String,
        vararg headers: String,
    ): String = (headers.toList() + "" + body).joinToString("\r\n")

    @Test
    fun unsignedReplyCountsBytes() {
        assertEquals(
            wire(
                "é\n",
                "HTTP/1.1 200 OK",
                "Content-Type: text/plain; charset=utf-8",
                "Content-Length: 3",
                "X-Extra: 1",
                "Connection: keep-alive",
            ),
            written(textAnswer(OK_STATUS, "é\n", mapOf("X-Extra" to "1"))),
        )
    }

    @Test
    fun signedReplyCarriesSignature() {
        val signature = ChannelAuth.answerSignature("token", "nonce", 409, "no\n".toByteArray())
        assertEquals(
            wire(
                "no\n",
                "HTTP/1.1 409 Conflict",
                "Content-Type: text/plain; charset=utf-8",
                "Content-Length: 3",
                "${ChannelAuth.ANSWER_HEADER}: $signature",
                "Connection: keep-alive",
            ),
            written(textAnswer(STALE_STATUS, "no\n"), "nonce"),
        )
    }
}

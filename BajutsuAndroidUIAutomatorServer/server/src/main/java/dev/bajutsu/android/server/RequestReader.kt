package dev.bajutsu.android.server

import java.io.ByteArrayOutputStream
import java.io.IOException
import java.io.InputStream
import java.nio.charset.StandardCharsets

/** Whether a request line has been read yet, so the caller can tell an idle peer from a fault. */
class Started {
    var value = false
}

/**
 * One parsed request: its method, the target (path plus any query), the `Authorization` value if
 * it sent one, and the body, empty when there is none.
 */
class Request(
    val method: String,
    val target: String,
    val authorization: String?,
    val body: String,
)

/**
 * Reads the requests of one connection. Pure, so it runs as a JVM test.
 *
 * Headers and body come off one byte stream because `Content-Length` counts bytes: a character
 * reader would take part of the next request along with a multi-byte body, and its own read-ahead
 * would hide where the body ends. The stream handed to [next] must therefore be the same buffered
 * instance for the whole connection, or bytes it has buffered are lost.
 */
object RequestReader {
    private const val CONTENT_LENGTH_HEADER = "content-length:"
    private const val AUTHORIZATION_HEADER = "authorization:"

    // Far above any text a scenario types, which is the only body a request carries.
    const val MAX_BODY_BYTES = 1 shl 20

    // Far above the longest request target the host sends.
    const val MAX_LINE_BYTES = 8192

    /**
     * The next request; null at end of input, an empty target if the request line does not parse.
     *
     * Always consumes the whole body, which became load-bearing once the connection is reused: bytes
     * left unread would be parsed as the *next* request on it, so a desynchronized connection would
     * answer wrong rather than fail. Only `/type` and `/keys` read what it holds. Nothing here logs
     * the body or its length, because a typed value may be a secret.
     */
    fun next(input: InputStream, started: Started, warn: (String) -> Unit): Request? {
        val requestLine = readLine(input) ?: return null
        started.value = true
        val words = requestLine.split(' ')
        val target = words.getOrNull(1) ?: return Request("", "", null, "")
        // Drain the remaining request headers so the client sees a clean, complete exchange.
        var contentLength = 0
        var authorization: String? = null
        while (true) {
            val line = readLine(input) ?: break
            if (line.isEmpty()) break
            if (line.startsWith(CONTENT_LENGTH_HEADER, ignoreCase = true)) {
                // A body of unknown length cannot be drained, so it would be read as the next
                // request line: refuse rather than desynchronize the connection.
                val declared = line.substringAfter(':').trim().toIntOrNull()
                if (declared == null || declared < 0) {
                    warn("unreadable Content-Length; ending the connection")
                    return Request("", "", null, "")
                }
                contentLength = declared
            } else if (line.startsWith(AUTHORIZATION_HEADER, ignoreCase = true)) {
                authorization = line.substringAfter(':').trim()
            }
        }
        // The body is read before the request can be authenticated, since the signature covers it,
        // so its size is bounded here: an unbounded one would let any client exhaust the heap.
        if (contentLength > MAX_BODY_BYTES) {
            warn("request body over $MAX_BODY_BYTES bytes; ending the connection")
            return Request("", "", null, "")
        }
        val body = ByteArray(contentLength)
        var filled = 0
        while (filled < body.size) {
            val read = input.read(body, filled, body.size - filled)
            // A peer gone mid-body: nothing was served, and a partial text must not reach `/type`.
            if (read < 0) {
                warn("connection ended mid-body; nothing was served")
                return null
            }
            filled += read
        }
        // Decoded once, whole: a read can end inside a multi-byte character.
        return Request(words[0], target, authorization, String(body, StandardCharsets.UTF_8))
    }

    /**
     * One line without its `\n` or `\r\n`; null when the input has already ended.
     *
     * Bounded like the body, and before authentication just as it is: any app on the device can open
     * the loopback port, so a line that never ends must not exhaust the heap. The server's accept
     * loop catches the exception and drops that one connection.
     */
    private fun readLine(input: InputStream): String? {
        val line = ByteArrayOutputStream()
        while (true) {
            val byte = input.read()
            if (byte == '\n'.code) break
            if (byte < 0) {
                if (line.size() == 0) return null
                break
            }
            line.write(byte)
            if (line.size() > MAX_LINE_BYTES) {
                throw IOException("request line over $MAX_LINE_BYTES bytes")
            }
        }
        return String(line.toByteArray(), StandardCharsets.UTF_8).removeSuffix("\r")
    }
}

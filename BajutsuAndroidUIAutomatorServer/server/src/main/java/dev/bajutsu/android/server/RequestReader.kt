package dev.bajutsu.android.server

import java.io.ByteArrayOutputStream
import java.io.IOException
import java.io.InputStream
import java.net.URLDecoder
import java.nio.charset.StandardCharsets

/** Whether a request line has been read yet, so the caller can tell an idle peer from a fault. */
class Started {
    /** True once the request line has arrived. */
    var value = false
}

/** One parsed request. */
class Request(
    /** The HTTP method. */
    val method: String,
    /** The path plus any query. */
    val target: String,
    /** The `Authorization` value, or null when none was sent. */
    val authorization: String?,
    /** The body, empty when there is none. */
    val body: String,
) {
    /** One query parameter's decoded value, or null when the target does not carry it. */
    fun param(name: String): String? {
        val query = target.substringAfter('?', "")
        for (param in query.split('&')) {
            if (param.startsWith("$name=")) {
                return URLDecoder.decode(param.removePrefix("$name="), "UTF-8")
            }
        }
        return null
    }
}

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

    /** Far above any text a scenario types, which is the only body a request carries. */
    const val MAX_BODY_BYTES = 1 shl 20

    /** Far above the longest request target the host sends. */
    const val MAX_LINE_BYTES = 8192

    /**
     * The next request; null at end of input, an empty target if the request line does not parse.
     *
     * Always consumes the whole body, which became load-bearing once the connection is reused: bytes
     * left unread would be parsed as the *next* request on it, so a desynchronized connection would
     * answer wrong rather than fail. Only `/type` and `/keys` read what it holds. Nothing here logs
     * the body or its length, because a typed value may be a secret.
     */
    fun next(
        input: InputStream,
        started: Started,
        warn: (String) -> Unit,
    ): Request? {
        val requestLine = readLine(input) ?: return null
        started.value = true
        return readRest(requestLine.split(' '), input, warn)
    }

    private fun readRest(
        words: List<String>,
        input: InputStream,
        warn: (String) -> Unit,
    ): Request? {
        val target = words.getOrNull(1)
        val headers = target?.let { readHeaders(input, warn) }
        return if (target == null || headers == null) {
            Request("", "", null, "")
        } else {
            readBody(input, headers.contentLength, warn)?.let { Request(words[0], target, headers.authorization, it) }
        }
    }

    private data class Headers(
        val contentLength: Int,
        val authorization: String?,
    )

    // Drains the header lines so the client sees a clean, complete exchange; null when they announce a
    // body this server will not take.
    private fun readHeaders(
        input: InputStream,
        warn: (String) -> Unit,
    ): Headers? {
        var contentLength = 0
        var authorization: String? = null
        var readable = true
        for (line in generateSequence { readLine(input) }.takeWhile { it.isNotEmpty() }) {
            if (line.startsWith(CONTENT_LENGTH_HEADER, ignoreCase = true)) {
                // A body of unknown length cannot be drained, so it would be read as the next
                // request line: refuse rather than desynchronize the connection.
                val declared = line.substringAfter(':').trim().toIntOrNull()
                readable = declared != null && declared >= 0
                if (!readable) break
                contentLength = checkNotNull(declared)
            } else if (line.startsWith(AUTHORIZATION_HEADER, ignoreCase = true)) {
                authorization = line.substringAfter(':').trim()
            }
        }
        // The body is read before the request can be authenticated, since the signature covers it,
        // so its size is bounded here: an unbounded one would let any client exhaust the heap.
        val refusal =
            when {
                !readable -> "unreadable Content-Length; ending the connection"
                contentLength > MAX_BODY_BYTES -> "request body over $MAX_BODY_BYTES bytes; ending the connection"
                else -> null
            }
        refusal?.let(warn)
        return if (refusal == null) Headers(contentLength, authorization) else null
    }

    // The body's text, or null when the peer went away before sending all of it.
    private fun readBody(
        input: InputStream,
        length: Int,
        warn: (String) -> Unit,
    ): String? {
        val body = ByteArray(length)
        var filled = 0
        var gone = false
        while (!gone && filled < body.size) {
            val read = input.read(body, filled, body.size - filled)
            if (read < 0) gone = true else filled += read
        }
        // A peer gone mid-body: nothing was served, and a partial text must not reach `/type`.
        if (gone) warn("connection ended mid-body; nothing was served")
        // Decoded once, whole: a read can end inside a multi-byte character.
        return if (gone) null else String(body, StandardCharsets.UTF_8)
    }

    // One line without its `\n` or `\r\n`; null when the input has already ended.
    //
    // Bounded like the body, and before authentication just as it is: any app on the device can open
    // the loopback port, so a line that never ends must not exhaust the heap. The server's accept
    // loop catches the exception and drops that one connection.
    private fun readLine(input: InputStream): String? {
        var byte = input.read()
        if (byte < 0) return null
        val line = ByteArrayOutputStream()
        while (byte >= 0 && byte != '\n'.code) {
            line.write(byte)
            if (line.size() > MAX_LINE_BYTES) {
                throw IOException("request line over $MAX_LINE_BYTES bytes")
            }
            byte = input.read()
        }
        return String(line.toByteArray(), StandardCharsets.UTF_8).removeSuffix("\r")
    }
}

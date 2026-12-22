package dev.bajutsu.android.server

import android.util.Log
import java.io.BufferedReader
import java.net.URLDecoder
import java.nio.charset.StandardCharsets

// Read so a body can be taken off a reused connection; see [RequestReader].
private const val CONTENT_LENGTH_HEADER = "content-length:"
private const val AUTHORIZATION_HEADER = "authorization:"

// Far above any text a scenario types, which is the only body a request carries.
private const val MAX_BODY_BYTES = 1 shl 20
private const val DRAIN_CHUNK = 4096

/**
 * One parsed request: its method, the target (path plus any query), the `Authorization` value if
 * it sent one, and the body, empty when there is none.
 */
internal class Request(
    val method: String,
    val target: String,
    val authorization: String?,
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

    /** An integer parameter the request cannot be served without, never defaulted. */
    fun requiredInt(name: String): Int = param(name)?.toIntOrNull() ?: refuse(BAD_REQUEST, "no usable $name\n")

    /**
     * The `since` device-clock mark from a `?since=<mark>` target, or null if absent.
     *
     * Parsed as a Double because the host carries the mark as one (BE-0332 Unit 4); a malformed value
     * yields null, so the read simply does not wait rather than failing.
     */
    fun since(): Double? = param("since")?.toDoubleOrNull()

    /**
     * How long this request may wait, as the host asked. The host names it because the host's own
     * timeout is what it has to fit inside (`adb_resident/budgets.py`); a target without the parameter
     * gets the default, and a malformed or negative value cannot unbound the wait.
     */
    fun budgetMs(): Long =
        param("budgetMs")?.toLongOrNull()?.coerceIn(0L, DEFAULT_WAIT_BUDGET_MS)
            ?: DEFAULT_WAIT_BUDGET_MS

    /**
     * The longest any one idle wait of this request may take: [IDLE_WAIT_MS], or 0 when the host sent
     * `idle=0`. A diagnostic for the stage baseline of BE-0537 only: with it the same dump runs with
     * its idle waits cut to nothing, which separates what the waits cost from what the walk costs.
     * Nothing but the exact value `0` changes the cap, so a malformed one cannot lengthen a wait.
     */
    fun idleCapMs(): Long = if (param("idle") == "0") 0L else IDLE_WAIT_MS

    /**
     * Whether this request asked for the direct tree read (BE-0537): `read=traverse`. Anything else,
     * or no parameter, keeps `UiDevice.dumpWindowHierarchy`, so an older host reads exactly as before.
     */
    fun readsByTraversal(): Boolean = param("read") == "traverse"
}

/** Reads the requests of one connection, one after the other. */
internal class RequestReader(
    private val reader: BufferedReader,
) {
    /** Whether the current request's line has been read, so the caller can tell an idle peer from a fault. */
    var started = false
        private set

    /**
     * The next request; null at end of input, an empty target if the request line does not parse.
     *
     * Always consumes the whole body, which became load-bearing once the connection is reused: bytes
     * left unread would be parsed as the *next* request on it, so a desynchronized connection would
     * answer wrong rather than fail. Only `/type` and `/keys` read what it holds. Nothing here logs the body or
     * its length, because a typed value may be a secret.
     */
    fun next(): Request? {
        started = false
        val requestLine = reader.readLine() ?: return null
        started = true
        val words = requestLine.split(' ')
        return if (words.size < 2) malformed() else readRest(words[0], words[1])
    }

    private fun malformed() = Request("", "", null, "")

    private fun readRest(
        method: String,
        target: String,
    ): Request? {
        // Drain the remaining request headers so the client sees a clean, complete exchange.
        var contentLength = 0
        var authorization: String? = null
        for (line in generateSequence { reader.readLine() }.takeWhile { it.isNotEmpty() }) {
            if (line.startsWith(CONTENT_LENGTH_HEADER, ignoreCase = true)) {
                contentLength = line.substringAfter(':').trim().toIntOrNull() ?: 0
            } else if (line.startsWith(AUTHORIZATION_HEADER, ignoreCase = true)) {
                authorization = line.substringAfter(':').trim()
            }
        }
        // The body is read before the request can be authenticated, since the signature covers it,
        // so its size is bounded here: an unbounded one would let any client exhaust the heap.
        if (contentLength > MAX_BODY_BYTES) {
            Log.w(TAG, "request body over $MAX_BODY_BYTES bytes; ending the connection")
            return malformed()
        }
        return readBody(contentLength)?.let { Request(method, target, authorization, it) }
    }

    // The body's text, or null when the peer went away before sending all of it.
    private fun readBody(contentLength: Int): String? {
        val body = StringBuilder()
        var left = contentLength
        val buffer = CharArray(DRAIN_CHUNK)
        while (left > 0) {
            val read = reader.read(buffer, 0, minOf(left, buffer.size))
            // A peer gone mid-body: nothing was served, and a partial text must not reach `/type`.
            if (read < 0) {
                Log.w(TAG, "connection ended mid-body; nothing was served")
                return null
            }
            val chunk = String(buffer, 0, read)
            body.append(chunk)
            left -= chunk.toByteArray(StandardCharsets.UTF_8).size
        }
        return body.toString()
    }
}

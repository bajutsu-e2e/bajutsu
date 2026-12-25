package dev.bajutsu.android.server

import android.os.SystemClock
import android.util.Log
import java.io.InputStream
import java.io.OutputStream
import java.net.Socket
import java.net.SocketTimeoutException
import java.nio.charset.StandardCharsets

private const val SO_TIMEOUT_MS = 5_000

/** Answers the requests of one connection, authenticating each with [token] (see [ChannelAuth]). */
internal class RequestLoop(
    private val token: String,
    private val session: Session,
) {
    /**
     * Serve requests on one connection until the peer stops sending, then let it close.
     *
     * A connection per request cost a fresh TCP handshake on every read, every clock probe and every
     * gesture — tens of milliseconds each, compounding across a scenario's many reads (BE-0407 unit
     * 21, the Android peer of unit 11's XCUITest keep-alive). The loop ends the way the iOS runner's
     * does: on a peer that has gone idle, on a request line that does not parse, and on a reply that
     * could not be written — ending the connection rather than desynchronizing it.
     *
     * Safe to serve serially because the host holds exactly one resident connection at a time: reads,
     * the clock probe and gestures all issue from the driver's own thread, and the one call that does
     * run on a worker — the overlapped screenshot (BE-0407 unit 2) — goes through `adb exec-out
     * screencap`, not through here.
     */
    fun serve(client: Socket) {
        // A stalled client (slow or incomplete request) must not block the single-threaded accept
        // loop: without a read timeout, a read would wait forever and wedge the whole server.
        // With the connection now reused, the same timeout doubles as the idle ceiling on it.
        client.soTimeout = SO_TIMEOUT_MS
        // A reply is small and the host blocks on it, so Nagle's delay buys nothing and can cost a
        // round trip's worth of latency on exactly the exchanges this unit is shortening.
        client.tcpNoDelay = true
        // One buffered stream for the whole connection; see [RequestReader].
        val input = client.getInputStream().buffered()
        val out = client.getOutputStream()
        do {
            val request = nextRequest(input)
            val open = request != null && serveOne(request, out)
        } while (open)
    }

    // The next request to serve, or null when the connection should end.
    private fun nextRequest(input: InputStream): Request? {
        // Two different silences, told apart because only one is ordinary. `soTimeout` governs
        // every read on the socket, so a timeout *after* the request line arrived is a fault the
        // host is blocking on — for `/act` it reaches the driver as "may or may not have
        // landed", when in fact nothing was injected — while one before it is a peer that simply
        // went quiet, the ordinary end of a reused connection.
        val started = Started()
        val request =
            try {
                RequestReader.next(input, started) { Log.w(TAG, it) }
            } catch (e: SocketTimeoutException) {
                if (started.value) {
                    Log.w(TAG, "connection went quiet mid-request; nothing was served", e)
                } else {
                    Log.d(TAG, "connection idle past ${SO_TIMEOUT_MS}ms; closing it", e)
                }
                null
            }
        if (request?.target?.isEmpty() == true) {
            // A request line that does not parse. With one connection per request this could
            // only be a bad client; with the connection reused it is the signature of the two
            // ends disagreeing about where the last reply ended, which is the one symptom that
            // would reveal such a desynchronization in the wild.
            Log.w(TAG, "malformed request line; ending the connection rather than guessing")
            return null
        }
        return request
    }

    // Answer one request; false when the connection must end because the request was not signed.
    private fun serveOne(
        request: Request,
        out: OutputStream,
    ): Boolean {
        val path = request.target.substringBefore('?')
        val nonce =
            ChannelAuth.signedNonce(
                token,
                request.method,
                request.target,
                request.body.toByteArray(StandardCharsets.UTF_8),
                request.authorization,
            )
        // `/health` alone answers an unsigned request. It states a number and nothing else, and
        // a host too old to sign has to be able to read that number to learn it is mismatched.
        val admitted = nonce != null || path == "/health"
        val answer =
            if (admitted) {
                answerTo(path, request)
            } else {
                Log.w(TAG, "refused an unauthenticated request; ending the connection")
                Answer("401 Unauthorized", "text/plain", "unauthenticated\n".toByteArray())
            }
        answer.writeTo(out, token, nonce)
        out.flush()
        return admitted
    }

    private fun answerTo(
        path: String,
        request: Request,
    ): Answer =
        try {
            when (path) {
                "/source" -> answerSource(session, request)
                "/act" -> answerAct(session, request)
                "/type" -> answerType(session, request)
                "/keys" -> answerKeys(session, request)
                "/setPickerValue" -> answerSetPickerValue(session, request)
                "/gesture" -> answerGesture(request)
                "/render-grid" -> answerRenderGrid(request)
                "/clock" -> textAnswer(OK_STATUS, SystemClock.uptimeMillis().toString())
                "/health" -> healthAnswer()
                else -> Answer("404 Not Found", "text/plain", "unknown path\n".toByteArray())
            }
        } catch (refusal: Refusal) {
            refusal.answer
        }

    private fun healthAnswer() =
        Answer(
            OK_STATUS,
            "application/json",
            """{"status":"ready","protocol":$RUNNER_PROTOCOL}""".toByteArray(StandardCharsets.UTF_8),
        )
}

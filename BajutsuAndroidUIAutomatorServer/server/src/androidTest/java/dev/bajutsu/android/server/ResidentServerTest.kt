package dev.bajutsu.android.server

import android.app.UiAutomation
import android.graphics.Bitmap
import android.graphics.Rect
import android.os.Build
import android.os.Bundle
import android.os.SystemClock
import android.util.Base64
import android.util.Log
import android.util.Xml
import android.view.InputDevice
import android.view.KeyCharacterMap
import android.view.KeyEvent
import android.view.MotionEvent
import android.view.accessibility.AccessibilityEvent
import android.view.accessibility.AccessibilityNodeInfo
import android.view.accessibility.AccessibilityWindowInfo
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import androidx.test.uiautomator.Configurator
import androidx.test.uiautomator.UiDevice
import java.io.BufferedReader
import java.io.ByteArrayOutputStream
import java.io.IOException
import java.io.OutputStream
import java.net.InetAddress
import java.net.ServerSocket
import java.net.Socket
import java.net.SocketTimeoutException
import java.net.URLDecoder
import java.nio.charset.StandardCharsets
import java.util.concurrent.TimeUnit
import java.util.concurrent.locks.ReentrantLock
import kotlin.concurrent.withLock
import org.junit.Test
import org.junit.runner.RunWith
import org.xmlpull.v1.XmlPullParser
import org.xmlpull.v1.XmlPullParserException
import org.xmlpull.v1.XmlSerializer

/**
 * The resident UI Automator server (BE-0245).
 *
 * `am instrument -w` runs this @Test, which never returns: it opens a socket and serves hierarchy
 * reads until the instrumentation is killed. That is the whole point — the `UiAutomation` session
 * behind [UiDevice] is created once and stays live, so each `GET /source` answers from an
 * already-warm session instead of paying `uiautomator dump`'s per-invocation startup (≈ 2.4 s).
 *
 * The body it returns is [UiDevice.dumpWindowHierarchy]'s XML, which shares its
 * `AccessibilityNodeInfoDumper` origin with `uiautomator dump`, so bajutsu's `parse_hierarchy`
 * consumes it unchanged.
 *
 * Transport is a hand-rolled HTTP/1.1 over a raw [ServerSocket] — the server answers a small, fixed
 * set of paths, so a full HTTP library would be dead weight. bajutsu reaches the socket over
 * `adb forward` (wired in a later slice); binding to loopback keeps it off the device network.
 *
 * Loopback does not keep it from the device's other apps, which share that interface. Every request
 * must therefore be signed with the secret the host started this instrumentation with, and every
 * answer is signed back ([ChannelAuth]); a request that is not is refused before it reaches a handler.
 *
 * Every `GET /source` also carries a read mark (BE-0332 Unit 3): the [android.app.UiAutomation]
 * session is already observing the accessibility event stream (that is how [UiDevice.waitForIdle]
 * works), so a listener records the device-clock time of the most recent event, and the header
 * [READ_MARK_HEADER] reports the value as of the served dump. `GET /clock` returns the device's
 * current [SystemClock.uptimeMillis] — the same clock [android.view.accessibility.AccessibilityEvent.getEventTime]
 * uses — so the host can take a "before the gesture" mark that a later read must postdate, with no
 * host-to-device clock skew. A `GET /source?since=<mark>` then blocks until an event postdates that
 * mark before dumping (BE-0332 Unit 4): the reader returns a tree the host's gesture has already
 * reached, rather than inferring *staleness* from two byte-identical dumps (the old barrier, which
 * read a late-but-settled tree as current). A bounded settle still runs after the mark gate to close
 * *tearing* — the window where Android has republished only some node bounds, so a lone dump captures
 * a half-updated tree — so the mark decides freshness while the settle keeps the wholeness the retired
 * barrier also gave. The XML body is unchanged, so bajutsu's `parse_hierarchy` still consumes it
 * as-is; the mark rides in the header.
 */
@RunWith(AndroidJUnit4::class)
class ResidentServerTest {

    // The secret this launch shares with the host that started it, and the nonce of the request
    // being answered. Plain fields because the server is serial by construction: one accept loop,
    // one connection, one request at a time.
    private var token = ""
    private var answerNonce: String? = null

    @Test
    fun serve() {
        // Refuse to serve at all rather than serve unauthenticated: without a secret there is
        // nothing to tell the host from any other app on the device.
        token = InstrumentationRegistry.getArguments().getString(ChannelAuth.TOKEN_ARGUMENT).orEmpty()
        check(token.isNotEmpty()) {
            "no ${ChannelAuth.TOKEN_ARGUMENT} argument; the resident server is started by bajutsu"
        }
        val instrumentation = InstrumentationRegistry.getInstrumentation()
        val device = UiDevice.getInstance(instrumentation)
        // The most recent accessibility event's device-clock time, plus a monitor a read blocks on
        // until an event postdates its requested mark (BE-0332 Units 3 and 4). The listener is
        // additive: UiAutomation keeps its own internal event bookkeeping (what `waitForIdle` rests
        // on), so observing here does not disturb it.
        val readMark = ReadMark()
        instrumentation.uiAutomation.setOnAccessibilityEventListener { event ->
            readMark.record(event)
        }
        // The IPv4 loopback by address, not `getLoopbackAddress()`, which answers `::1` on a device
        // that prefers IPv6. `adb forward` tries IPv4 first, so a server on `::1` would leave
        // 127.0.0.1 free for another process to listen on and be reached ahead of this one.
        val loopback = InetAddress.getByAddress(byteArrayOf(127, 0, 0, 1))
        ServerSocket(PORT, BACKLOG, loopback).use { server ->
            Log.i(TAG, "resident UI Automator server listening on 127.0.0.1:$PORT")
            while (true) {
                // Keep the loop — and so the warm session — alive across a bad connection: a
                // broken pipe or abrupt disconnect on one request must not kill the resident
                // @Test, or every read would pay `uiautomator dump`'s startup cost again.
                try {
                    server.accept().use { client -> handle(client, device, readMark) }
                } catch (e: Exception) {
                    Log.w(TAG, "dropped one connection", e)
                }
            }
        }
    }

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
    private fun handle(client: Socket, device: UiDevice, readMark: ReadMark) {
        // A stalled client (slow or incomplete request) must not block the single-threaded accept
        // loop: without a read timeout, readLine() would wait forever and wedge the whole server.
        // With the connection now reused, the same timeout doubles as the idle ceiling on it.
        client.soTimeout = SO_TIMEOUT_MS
        // A reply is small and the host blocks on it, so Nagle's delay buys nothing and can cost a
        // round trip's worth of latency on exactly the exchanges this unit is shortening.
        client.tcpNoDelay = true
        val reader = client.getInputStream().bufferedReader(StandardCharsets.UTF_8)
        val out = client.getOutputStream()
        while (true) {
            // Two different silences, told apart because only one is ordinary. `soTimeout` governs
            // every read on the socket, so a timeout *after* the request line arrived is a fault the
            // host is blocking on — for `/act` it reaches the driver as "may or may not have
            // landed", when in fact nothing was injected — while one before it is a peer that simply
            // went quiet, the ordinary end of a reused connection.
            val started = Started()
            val request = try {
                readRequest(reader, started) ?: return
            } catch (e: SocketTimeoutException) {
                if (started.value) {
                    Log.w(TAG, "connection went quiet mid-request; nothing was served", e)
                } else {
                    Log.d(TAG, "connection idle past ${SO_TIMEOUT_MS}ms; closing it", e)
                }
                return
            }
            val target = request.target
            if (target.isEmpty()) {
                // A request line that does not parse. With one connection per request this could
                // only be a bad client; with the connection reused it is the signature of the two
                // ends disagreeing about where the last reply ended, which is the one symptom that
                // would reveal such a desynchronization in the wild.
                Log.w(TAG, "malformed request line; ending the connection rather than guessing")
                return
            }
            val path = target.substringBefore('?')
            answerNonce = ChannelAuth.signedNonce(
                token,
                request.method,
                target,
                request.body.toByteArray(StandardCharsets.UTF_8),
                request.authorization,
            )
            // `/health` alone answers an unsigned request. It states a number and nothing else, and
            // a host too old to sign has to be able to read that number to learn it is mismatched.
            if (answerNonce == null && path != "/health") {
                Log.w(TAG, "refused an unauthenticated request; ending the connection")
                respond(out, "401 Unauthorized", "text/plain", "unauthenticated\n".toByteArray())
                out.flush()
                return
            }
            when (path) {
                "/source" -> respondSource(out, device, readMark, target)
                "/act" -> respondAct(out, device, readMark, target)
                "/type" -> respondType(out, device, readMark, target, request.body)
                "/keys" -> respondKeys(out, device, readMark, target, request.body)
                "/setPickerValue" -> respondSetPickerValue(out, device, readMark, target)
                "/gesture" -> respondGesture(out, target)
                "/render-grid" -> respondRenderGrid(out, target)
                "/clock" ->
                    respond(
                        out,
                        "200 OK",
                        "text/plain; charset=utf-8",
                        SystemClock.uptimeMillis().toString().toByteArray(StandardCharsets.UTF_8),
                    )
                "/health" ->
                    respond(
                        out,
                        "200 OK",
                        "application/json",
                        """{"status":"ready","protocol":$RUNNER_PROTOCOL}"""
                            .toByteArray(StandardCharsets.UTF_8),
                    )
                else -> respond(out, "404 Not Found", "text/plain", "unknown path\n".toByteArray())
            }
            out.flush()
        }
    }

    /** Whether a request line has been read yet, so the caller can tell an idle peer from a fault. */
    private class Started {
        var value = false
    }

    /**
     * One parsed request: its method, the target (path plus any query), the `Authorization` value if
     * it sent one, and the body, empty when there is none.
     */
    private class Request(
        val method: String,
        val target: String,
        val authorization: String?,
        val body: String,
    )

    /**
     * The next request; null at end of input, an empty target if the request line does not parse.
     *
     * Always consumes the whole body, which became load-bearing once the connection is reused: bytes
     * left unread would be parsed as the *next* request on it, so a desynchronized connection would
     * answer wrong rather than fail. Only `/type` and `/keys` read what it holds. Nothing here logs the body or
     * its length, because a typed value may be a secret.
     */
    private fun readRequest(reader: BufferedReader, started: Started): Request? {
        val requestLine = reader.readLine() ?: return null
        started.value = true
        val words = requestLine.split(' ')
        val target = words.getOrNull(1) ?: return Request("", "", null, "")
        // Drain the remaining request headers so the client sees a clean, complete exchange.
        var contentLength = 0
        var authorization: String? = null
        while (true) {
            val line = reader.readLine() ?: break
            if (line.isEmpty()) break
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
            return Request("", "", null, "")
        }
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
        return Request(words[0], target, authorization, body.toString())
    }

    /** One query parameter's decoded value, or null when the target does not carry it. */
    private fun paramOf(target: String, name: String): String? {
        val query = target.substringAfter('?', "")
        for (param in query.split('&')) {
            if (param.startsWith("$name=")) {
                return URLDecoder.decode(param.removePrefix("$name="), "UTF-8")
            }
        }
        return null
    }

    /**
     * The `since` device-clock mark from a `?since=<mark>` target, or null if absent.
     *
     * Parsed as a Double because the host carries the mark as one (BE-0332 Unit 4); a malformed value
     * yields null, so the read simply does not wait rather than failing.
     */
    private fun sinceOf(target: String): Double? = paramOf(target, "since")?.toDoubleOrNull()

    /**
     * How long this request may wait, as the host asked. The host names it because the host's own
     * timeout is what it has to fit inside (`adb_resident/budgets.py`); a target without the parameter
     * gets the default, and a malformed or negative value cannot unbound the wait.
     */
    private fun budgetOf(target: String): Long =
        paramOf(target, "budgetMs")?.toLongOrNull()?.coerceIn(0L, DEFAULT_WAIT_BUDGET_MS)
            ?: DEFAULT_WAIT_BUDGET_MS

    /**
     * The longest any one idle wait of this request may take: [IDLE_WAIT_MS], or 0 when the host sent
     * `idle=0`. A diagnostic for the stage baseline of BE-0537 only: with it the same dump runs with
     * its idle waits cut to nothing, which separates what the waits cost from what the walk costs.
     * Nothing but the exact value `0` changes the cap, so a malformed one cannot lengthen a wait.
     */
    private fun idleCapOf(target: String): Long =
        if (paramOf(target, "idle") == "0") 0L else IDLE_WAIT_MS

    /**
     * What one [settled] call ended with: the last read, whether two reads agreed on it, and the read
     * it was last compared against (null when no pair was ever read).
     */
    private class Settle<T>(val value: T, val closed: Boolean, val before: T? = null)

    /**
     * One request's allowance for waiting on the device, and the record of where it went.
     *
     * `UiDevice.waitForIdle()` waits up to 10 s by default, and on a screen that keeps publishing
     * accessibility events it waits all of it. `dumpWindowHierarchy` runs the same wait twice inside
     * itself, where no argument can reach it, so the bound goes through [Configurator]: the one
     * setting both read. Measured on a 10 Hz stopwatch screen on an API 34 emulator before this bound
     * existed: 120.9 s for one `GET /source`, twelve 10 s waits, against the host's 5 s timeout. Only
     * the wait is cut short, never replaced by a sleep: a screen that goes idle still releases it at
     * once.
     *
     * Safe as a process-wide setting because the accept loop serves one request at a time.
     */
    private class WaitBudget(
        private val label: String,
        private val device: UiDevice,
        private val budgetMs: Long,
        private val idleCapMs: Long,
    ) {
        private val startedAt = SystemClock.uptimeMillis()
        private val deadline = startedAt + budgetMs
        private var lapStart = startedAt
        private val laps = StringBuilder()

        private fun remaining(): Long = (deadline - SystemClock.uptimeMillis()).coerceAtLeast(0L)

        fun spent(): Boolean = remaining() == 0L

        /** One bounded idle wait. A cap per wait keeps the first from spending the whole budget. */
        fun awaitIdle() {
            Configurator.getInstance().waitForIdleTimeout = minOf(idleCapMs, remaining())
            device.waitForIdle()
            lap("idle")
        }

        /** Bound the waits inside the next dump, sharing what is left between them. */
        fun capDumpWaits() {
            Configurator.getInstance().waitForIdleTimeout =
                minOf(idleCapMs, remaining() / WAITS_PER_DUMP)
        }

        fun lap(stage: String) {
            val now = SystemClock.uptimeMillis()
            laps.append(stage).append('=').append(now - lapStart).append("ms ")
            lapStart = now
        }

        /**
         * Say where this request's time went. Logged before the reply goes out, so a request the host
         * has already given up on still leaves its record, loudest when it used the whole budget.
         */
        fun report() {
            val total = SystemClock.uptimeMillis() - startedAt
            val line = "$label waits: ${laps}total=${total}ms budget=${budgetMs}ms"
            if (total >= budgetMs) Log.w(TAG, line) else Log.d(TAG, line)
        }
    }

    /**
     * Resolve a target by its accessibility fields against a *fresh* dump and inject the gesture here,
     * in the warm session, rather than answering a coordinate the host will inject a round trip later.
     *
     * The host still decides *which* element a selector means — `resolve_unique` runs there, so an
     * ambiguous selector fails before anything is sent (Bajutsu determinism). What crosses is the
     * already-chosen element's identity: its `resource-id`, `content-desc`, `text`, and `class`, plus
     * its ordinal among the nodes that share all four and how many of those the host saw. The device's
     * only judgement is whether that identity still names the same number of nodes. It never falls back
     * to a coordinate the host computed: a mismatch answers [STALE_STATUS], and the host re-resolves.
     *
     * Fields rather than a digest, so the host and the device never have to agree on a hash. Fields
     * rather than an index into the whole dump, so the two do not have to agree on the *position* a
     * node sits at in their respective trees — but they do still have to agree on which *windows* the
     * tree includes, because `count` is a count: `matchingBounds` below drops SystemUI's own windows
     * the same way the host's `narrowed_root` does, so a node whose bare identity happens to
     * collide with an equally bare SystemUI container is not counted here when the host never counted
     * it either.
     *
     * The win is the gap. Resolving here puts the read and the injection microseconds apart in one
     * process, where the host path spends a round trip plus `adb shell input`'s JVM startup between
     * them — the window in which a still-settling screen moves out from under a computed coordinate.
     * The tree this resolves against is made current the same way [respondSource]'s is: a `since` mark
     * is honored first, so the bounds read here postdate the gesture the host is following up on. And
     * the gesture this injects is followed to its own publish before the answer goes out — see
     * [publishHeader], which is what lets the host skip the read-lag barrier for it (BE-0339 Unit 5).
     */
    private fun respondAct(out: OutputStream, device: UiDevice, readMark: ReadMark, target: String) {
        // Validated first, and never defaulted. A missing or malformed field here would otherwise
        // pick an element by assumption — `index` 0 of `count` 1 — which is exactly the guess this
        // endpoint exists to refuse. An identity field may legitimately be empty (a node with no
        // text), so presence is required and emptiness is not. Before the waits below, so a request
        // that cannot be served does not first spend the postdate budget earning its `400`.
        val kind = paramOf(target, "kind") ?: return respond(out, BAD_REQUEST, TEXT, "no kind\n".bytes())
        val index = paramOf(target, "index")?.toIntOrNull()
            ?: return respond(out, BAD_REQUEST, TEXT, "no usable index\n".bytes())
        val count = paramOf(target, "count")?.toIntOrNull()
            ?: return respond(out, BAD_REQUEST, TEXT, "no usable count\n".bytes())
        val want = IDENTITY_FIELDS.map {
            paramOf(target, it.first)
                ?: return respond(out, BAD_REQUEST, TEXT, "no ${it.first}\n".bytes())
        }
        val budget = WaitBudget("act", device, budgetOf(target), idleCapOf(target))
        budget.awaitIdle()
        sinceOf(target)?.let {
            readMark.awaitPostdate(it, POSTDATE_BUDGET_MS)
            budget.lap("postdate")
            budget.awaitIdle()
        }
        val matches = settledActBounds(device, want, budget, readsByTraversal(target))
        budget.report()
        if (matches.size != count || index !in matches.indices) {
            // Loudly stale, never a guess: the screen the host resolved on is not the screen here, so
            // acting on `matches[index]` would be acting on a different element. The host re-resolves.
            return respond(out, STALE_STATUS, TEXT, "stale: ${matches.size} of $count\n".bytes())
        }
        val bounds = matches[index]
        val x = bounds.centerX()
        val y = bounds.centerY()
        // Each injector's boolean return is the only signal that the touch actually reached the
        // screen — `UiDevice.click` / `.swipe` and `UiAutomation.injectInputEvent` (via
        // [injectDoubleTap]) all report `false` when the platform rejects the event. Answering
        // `200 OK` regardless would let a rejected injection reach the host as a landed gesture: no
        // step re-resolves or degrades, and only the scenario's own later assertion could ever catch
        // it. A non-200 here surfaces the rejection immediately (see [INJECT_FAILED_STATUS]).
        val injectedAt = SystemClock.uptimeMillis()
        val landed = when (kind) {
            "tap" -> device.click(x, y)
            "longPress" -> {
                // `UiDevice` has no press-and-hold, so a zero-length swipe over the requested duration
                // is the press: the same shape the host's `input swipe x y x y <ms>` takes, minus the
                // process startup. Steps pace the drag, so one step per ~10ms holds the contact down.
                val ms = paramOf(target, "durationMs")?.toIntOrNull() ?: DEFAULT_LONG_PRESS_MS
                device.swipe(x, y, x, y, (ms / SWIPE_STEP_MS).coerceAtLeast(1))
            }
            "doubleTap" -> injectDoubleTap(x, y)
            else -> return respond(out, BAD_REQUEST, TEXT, "unknown kind $kind\n".bytes())
        }
        if (!landed) {
            return respond(out, INJECT_FAILED_STATUS, TEXT, "$kind rejected by the platform\n".bytes())
        }
        respondLanded(
            out, device, readMark, injectedAt, paramOf(target, "tree") != "0", readsByTraversal(target),
            idleCapOf(target),
        )
    }

    /**
     * Move the `NumberPicker` wheel the host resolved to the row showing `value` (BE-0480).
     *
     * The opening is [respondAct]'s, so the wheel is addressed exactly as a tap target is: identity,
     * ordinal and count, validated without defaults, then re-found in a settled dump, answering
     * [STALE_STATUS] when the screen moved. From there the handler works on the accessibility node
     * rather than a coordinate. Each `ACTION_SCROLL_FORWARD` / `_BACKWARD` is the wheel's own one-row
     * step, and the value is read back after each one, so the walk stops on the named row or says
     * why it could not. No coordinate drag could promise that landing.
     *
     * Typing into the wheel's input field would take one request instead of many, but whether it
     * commits depends on the field's input filter and on focus leaving at the right time, which is
     * each app's configuration rather than the platform's (BE-0480 *Alternatives considered*).
     *
     * Every refusal after the stale check answers [UNPROCESSABLE_STATUS] with a reason token ahead of
     * the first colon in the body, which the host maps to its own error (`adb_resident.set_picker_value`).
     */
    private fun respondSetPickerValue(
        out: OutputStream,
        device: UiDevice,
        readMark: ReadMark,
        target: String,
    ) {
        val index = paramOf(target, "index")?.toIntOrNull()
            ?: return respond(out, BAD_REQUEST, TEXT, "no usable index\n".bytes())
        val count = paramOf(target, "count")?.toIntOrNull()
            ?: return respond(out, BAD_REQUEST, TEXT, "no usable count\n".bytes())
        val want = IDENTITY_FIELDS.map {
            paramOf(target, it.first)
                ?: return respond(out, BAD_REQUEST, TEXT, "no ${it.first}\n".bytes())
        }
        // Present but possibly empty, like an identity field: an empty row label is still a label.
        val value = paramOf(target, "value")
            ?: return respond(out, BAD_REQUEST, TEXT, "no value\n".bytes())
        val budget = WaitBudget("setPickerValue", device, budgetOf(target), IDLE_WAIT_MS)
        budget.awaitIdle()
        sinceOf(target)?.let {
            readMark.awaitPostdate(it, POSTDATE_BUDGET_MS)
            budget.lap("postdate")
            budget.awaitIdle()
        }
        // The wheel lookup keeps the dump: its idle waits guard the picker rows (BE-0537 Not doing).
        // Only the tree the landed reply carries follows `read=traverse`.
        val matches = settledActBounds(device, want, budget, traverse = false)
        budget.report()
        if (matches.size != count || index !in matches.indices) {
            return respond(out, STALE_STATUS, TEXT, "stale: ${matches.size} of $count\n".bytes())
        }
        val bounds = matches[index]
        // A throw mid-walk would otherwise drop the connection, which the host can only read as a
        // lost reply ("may have moved"); answering it names the cause instead.
        try {
            walkAndRespond(out, device, readMark, target, want, bounds, value)
        } catch (e: RuntimeException) {
            Log.w(TAG, "setPickerValue walk threw", e)
            respond(out, INJECT_FAILED_STATUS, TEXT, "the walk threw ${e.javaClass.simpleName}\n".bytes())
        }
    }

    private fun walkAndRespond(
        out: OutputStream,
        device: UiDevice,
        readMark: ReadMark,
        target: String,
        want: List<String>,
        bounds: Rect,
        value: String,
    ) {
        val wheel = when (val found = pickerWheelAt(bounds, want)) {
            is WheelSearch.Found -> found.node
            WheelSearch.Absent ->
                return refusePicker(out, NOT_A_PICKER_WHEEL, "no android.widget.NumberPicker at $bounds")
            is WheelSearch.Ambiguous ->
                return refusePicker(
                    out,
                    PICKER_WHEEL_AMBIGUOUS,
                    "${found.count} nodes match the wheel's identity at $bounds",
                )
            WheelSearch.TooLarge ->
                return respond(
                    out,
                    INJECT_FAILED_STATUS,
                    TEXT,
                    "the node search stopped at $FOCUS_WALK_LIMIT nodes before $bounds\n".bytes(),
                )
        }
        val start = wheelValue(wheel)
            ?: return refusePicker(out, NOT_A_PICKER_WHEEL, "the wheel at $bounds shows no input row")
        // Taken before the first step, for the reason [publishHeader] gives for `injectedAt`.
        val injectedAt = SystemClock.uptimeMillis()
        val walk = walkWheel(wheel, start, value)
        val rows = walk.rows
        when (walk.end) {
            WalkEnd.LANDED ->
                respondLanded(
                    out, device, readMark, injectedAt, paramOf(target, "tree") != "0",
                    readsByTraversal(target), IDLE_WAIT_MS,
                )
            WalkEnd.ABSENT ->
                refusePicker(out, PICKER_VALUE_ABSENT, "the wheel holds no row \"$value\" ($rows rows walked)")
            WalkEnd.IMMOVABLE ->
                refusePicker(out, PICKER_IMMOVABLE, "the wheel at $bounds refused both scroll directions")
            WalkEnd.STALLED ->
                refusePicker(
                    out,
                    PICKER_WALK_EXHAUSTED,
                    "row $rows did not change within ${2 * PICKER_ROW_BUDGET_MS}ms",
                )
            WalkEnd.ROW_CAP ->
                refusePicker(out, PICKER_WALK_EXHAUSTED, "hit the $MAX_PICKER_ROWS-row cap before the row")
            WalkEnd.DEADLINE ->
                refusePicker(
                    out,
                    PICKER_WALK_EXHAUSTED,
                    "hit the ${walkDeadlineMs()}ms deadline after $rows rows",
                )
            WalkEnd.UNSETTLED ->
                respond(out, INJECT_FAILED_STATUS, TEXT, "the wheel left the row after reaching it\n".bytes())
            WalkEnd.LOST ->
                respond(out, INJECT_FAILED_STATUS, TEXT, "the wheel left the screen mid-walk\n".bytes())
        }
    }

    private enum class WalkEnd { LANDED, ABSENT, IMMOVABLE, STALLED, ROW_CAP, DEADLINE, UNSETTLED, LOST }

    private class Walk(val end: WalkEnd, val rows: Int)

    private sealed interface WheelSearch {
        class Found(val node: AccessibilityNodeInfo) : WheelSearch
        class Ambiguous(val count: Int) : WheelSearch
        object Absent : WheelSearch
        object TooLarge : WheelSearch
    }

    /**
     * Step `wheel` one row at a time until it shows `value`, and say how the walk ended.
     *
     * The first pass goes toward the value when both read as integers, so a non-wrapping year wheel
     * takes the short way; otherwise it goes forward. A pass ends at an edge, which `NumberPicker`
     * signals by refusing the scroll action, and the second pass walks back the other way. That
     * also covers rows whose numeric order is not monotonic. A wrapping wheel never refuses, and
     * coming back to where it started is what ends its walk. A wheel that refuses its very first step
     * both ways (a disabled one) ends as [WalkEnd.IMMOVABLE], so the host does not report a missing
     * row.
     *
     * A row that does not change across two row budgets ends the walk as [WalkEnd.STALLED] rather
     * than as an edge. Turning back there would be unsafe: the next action first completes the step
     * still in flight, so a read could show the target row an instant before the wheel moves on.
     * For the same reason a landing must hold for [PICKER_LANDING_HOLD_MS] before it counts.
     */
    private fun walkWheel(wheel: AccessibilityNodeInfo, start: String, value: String): Walk {
        if (start == value) return Walk(WalkEnd.LANDED, 0)
        val forward = AccessibilityNodeInfo.AccessibilityAction.ACTION_SCROLL_FORWARD.id
        val backward = AccessibilityNodeInfo.AccessibilityAction.ACTION_SCROLL_BACKWARD.id
        val from = start.trim().toLongOrNull()
        val to = value.trim().toLongOrNull()
        val first = if (from != null && to != null && to < from) backward else forward
        val passes = listOf(first, if (first == forward) backward else forward)
        val deadline = SystemClock.uptimeMillis() + walkDeadlineMs()
        var rows = 0
        var moved = false
        var current = start
        for ((pass, action) in passes.withIndex()) {
            while (true) {
                if (rows >= MAX_PICKER_ROWS) return Walk(WalkEnd.ROW_CAP, rows)
                if (SystemClock.uptimeMillis() >= deadline) return Walk(WalkEnd.DEADLINE, rows)
                if (!wheel.refresh()) return Walk(WalkEnd.LOST, rows)
                val stepStarted = SystemClock.uptimeMillis()
                if (!wheel.performAction(action)) break
                rows++
                moved = true
                val before = current
                current = rowChanged(wheel, before) ?: return Walk(WalkEnd.LOST, rows)
                if (current == before) current = rowChanged(wheel, before) ?: return Walk(WalkEnd.LOST, rows)
                // The row labels stay out of the log, as the typed text does in `/type`.
                Log.d(TAG, "picker row $rows took ${SystemClock.uptimeMillis() - stepStarted}ms")
                if (current == before) return Walk(WalkEnd.STALLED, rows)
                if (current == value) {
                    val held = rowHolds(wheel, value) ?: return Walk(WalkEnd.LOST, rows)
                    return Walk(if (held) WalkEnd.LANDED else WalkEnd.UNSETTLED, rows)
                }
                if (pass == 0 && current == start) return Walk(WalkEnd.ABSENT, rows)
            }
        }
        return Walk(if (moved) WalkEnd.ABSENT else WalkEnd.IMMOVABLE, rows)
    }

    /**
     * The wheel's value once it differs from `before`, or `before` itself when one row's budget runs
     * out first; null when the wheel is gone. A condition wait polled at [PICKER_POLL_MS]: the row
     * changes when `NumberPicker`'s own one-row animation ends, which no idle wait tracks (an idle
     * wait needs a quiet spell longer than the whole animation).
     */
    private fun rowChanged(wheel: AccessibilityNodeInfo, before: String): String? {
        val deadline = SystemClock.uptimeMillis() + PICKER_ROW_BUDGET_MS
        while (true) {
            if (!wheel.refresh()) return null
            val now = wheelValue(wheel) ?: return null
            if (now != before || SystemClock.uptimeMillis() >= deadline) return now
            SystemClock.sleep(PICKER_POLL_MS)
        }
    }

    /** Whether the wheel still shows `value` throughout [PICKER_LANDING_HOLD_MS]; null when it is gone. */
    private fun rowHolds(wheel: AccessibilityNodeInfo, value: String): Boolean? {
        val until = SystemClock.uptimeMillis() + PICKER_LANDING_HOLD_MS
        while (true) {
            if (!wheel.refresh()) return null
            val now = wheelValue(wheel) ?: return null
            if (now != value) return false
            if (SystemClock.uptimeMillis() >= until) return true
            SystemClock.sleep(PICKER_POLL_MS)
        }
    }

    /**
     * The one `NumberPicker` node whose on-screen bounds are `bounds` and whose identity is `want`,
     * searching every window but SystemUI's, as [matchingBounds] does. The dump reports bounds
     * clipped to the window, so a node matches on its window-clipped bounds as well as its raw ones.
     * Two such nodes (a dialog's wheel over the screen's own) answer [WheelSearch.Ambiguous] rather
     * than a guess, the same refusal the host gives an ambiguous selector.
     */
    private fun pickerWheelAt(bounds: Rect, want: List<String>): WheelSearch {
        val automation = InstrumentationRegistry.getInstrumentation().uiAutomation
        val found = mutableListOf<AccessibilityNodeInfo>()
        var visited = 0
        for (window in automation.windows) {
            val root = window.root ?: continue
            val pkg = root.packageName?.toString()
            if (pkg != null && pkg in SYSTEM_DECOR_PACKAGES) continue
            val windowBounds = Rect().also(window::getBoundsInScreen)
            val pending = ArrayDeque(listOf(root))
            while (pending.isNotEmpty()) {
                if (visited++ >= FOCUS_WALK_LIMIT) return WheelSearch.TooLarge
                val node = pending.removeFirst()
                val raw = Rect().also(node::getBoundsInScreen)
                val clipped = Rect(raw).also { it.intersect(windowBounds) }
                if ((raw == bounds || clipped == bounds) && identityOf(node) == want) found.add(node)
                for (i in 0 until node.childCount) node.getChild(i)?.let(pending::addLast)
            }
        }
        return when {
            found.size > 1 -> WheelSearch.Ambiguous(found.size)
            found.isEmpty() || found[0].className?.toString() != NUMBER_PICKER_CLASS -> WheelSearch.Absent
            else -> WheelSearch.Found(found[0])
        }
    }

    /** A node's four identity fields, in [IDENTITY_FIELDS] order, as the dump would report them. */
    private fun identityOf(node: AccessibilityNodeInfo): List<String> = listOf(
        node.viewIdResourceName.orEmpty(),
        node.contentDescription?.toString().orEmpty(),
        node.text?.toString().orEmpty(),
        node.className?.toString().orEmpty(),
    )

    /**
     * The row a wheel shows as selected: the text of its `numberpicker_input` child. Null when the
     * child is missing, gone, or carries no text, so an unreadable row never reads as an empty label.
     */
    private fun wheelValue(wheel: AccessibilityNodeInfo): String? {
        for (i in 0 until wheel.childCount) {
            val child = wheel.getChild(i) ?: continue
            if (child.viewIdResourceName == NUMBER_PICKER_INPUT_ID) {
                // The child can come from the connection's node cache, whose text may predate the step.
                if (!child.refresh()) return null
                return child.text?.toString()
            }
        }
        return null
    }

    private fun walkDeadlineMs(): Long = MAX_PICKER_ROWS * PICKER_ROW_BUDGET_MS

    private fun refusePicker(out: OutputStream, reason: String, detail: String) =
        respond(out, UNPROCESSABLE_STATUS, TEXT, "$reason: $detail\n".bytes())

    /**
     * Inject one two-finger gesture along the contact paths the host computed — a `pinch` or `rotate`.
     *
     * The host resolves the target and derives both contacts from its frame, as it does for the rooted
     * `sendevent` sweep this route stands in for; only the injector moves here. `UiAutomation` injects
     * with the shell's privilege, so no root is needed — which is the whole point of the endpoint.
     * Points arrive in the dump's own pixel space, the same space the host read them from.
     *
     * Every field is required and none is defaulted: a gesture built on a guessed point would land
     * somewhere the host never asked for. The reply is `200` only when the platform accepted every
     * event, and [INJECT_FAILED_STATUS] otherwise — the same contract as [respondAct].
     */
    private fun respondGesture(out: OutputStream, target: String) {
        val coords = GESTURE_FIELDS.map {
            paramOf(target, it)?.toIntOrNull()
                ?: return respond(out, BAD_REQUEST, TEXT, "no usable $it\n".bytes())
        }
        val durationMs = paramOf(target, "durationMs")?.toLongOrNull()?.takeIf { it > 0 }
            ?: return respond(out, BAD_REQUEST, TEXT, "no usable durationMs\n".bytes())
        val steps = paramOf(target, "steps")?.toIntOrNull()?.takeIf { it > 0 }
            ?: return respond(out, BAD_REQUEST, TEXT, "no usable steps\n".bytes())
        // x0s y0s x0e y0e x1s y1s x1e y1e, in the order GESTURE_FIELDS names them.
        val first = Contact(coords[0], coords[1], coords[2], coords[3])
        val second = Contact(coords[4], coords[5], coords[6], coords[7])
        if (!injectTwoFinger(first, second, durationMs, steps)) {
            return respond(out, INJECT_FAILED_STATUS, TEXT, "gesture rejected by the platform\n".bytes())
        }
        respond(out, "200 OK", TEXT, "ok\n".bytes())
    }

    /**
     * Answer `GET /render-grid?cell=<pixels>`: one mean-luminance byte per cell of the screen
     * (BE-0547 unit 3).
     *
     * The grid is computed here, so no image is encoded and no `screencap` subprocess runs, and only
     * the cells cross the transport. The body is the cells in row order; the grid's shape and capture
     * time ride in headers. The capture time is read *before* the screenshot, so a grid never claims
     * to be newer than its pixels. It is on the same clock `GET /clock` answers with.
     */
    private fun respondRenderGrid(out: OutputStream, target: String) {
        val cell = paramOf(target, "cell")?.toIntOrNull()?.takeIf { it > 0 }
            ?: return respond(out, BAD_REQUEST, TEXT, "no usable cell\n".bytes())
        val (capturedAt, shot) = captureWhenAvailable()
            ?: return respond(out, INJECT_FAILED_STATUS, TEXT, "no screenshot\n".bytes())
        // The capture may be a hardware bitmap, whose pixels cannot be read directly.
        val readable = if (shot.config == Bitmap.Config.ARGB_8888) {
            shot
        } else {
            val copy = shot.copy(Bitmap.Config.ARGB_8888, false)
            shot.recycle()
            copy ?: return respond(out, INJECT_FAILED_STATUS, TEXT, "no readable bitmap\n".bytes())
        }
        val columns = (readable.width + cell - 1) / cell
        val rows = (readable.height + cell - 1) / cell
        val luma = luminanceGrid(readable, cell, columns, rows)
        readable.recycle()
        respond(
            out,
            "200 OK",
            "application/octet-stream",
            luma,
            mapOf(
                GRID_COLUMNS_HEADER to columns.toString(),
                GRID_ROWS_HEADER to rows.toString(),
                GRID_CAPTURED_AT_HEADER to capturedAt.toString(),
            ),
        )
    }

    /**
     * The screen and the device-clock time read just before it, or null once the budget is spent.
     *
     * `takeScreenshot` returns null while the compositor has no frame to hand out, which an emulator
     * does briefly while a window animates in, such as the keyboard. Retrying until a capture exists
     * is a condition wait with a ceiling, not a fixed pause.
     */
    private fun captureWhenAvailable(): Pair<Long, Bitmap>? {
        val automation = InstrumentationRegistry.getInstrumentation().uiAutomation
        val deadline = SystemClock.uptimeMillis() + CAPTURE_BUDGET_MS
        while (true) {
            val capturedAt = SystemClock.uptimeMillis()
            automation.takeScreenshot()?.let { return Pair(capturedAt, it) }
            if (SystemClock.uptimeMillis() >= deadline) return null
            SystemClock.sleep(CAPTURE_POLL_MS)
        }
    }

    /**
     * The mean luminance of each `cell`-pixel square, in row order.
     *
     * One band of cell rows is read at a time, so the whole screen is never held twice. A cell at the
     * right or bottom edge averages only the pixels that exist. The weights are Rec. 601's, in 8-bit
     * fixed point.
     */
    private fun luminanceGrid(bitmap: Bitmap, cell: Int, columns: Int, rows: Int): ByteArray {
        val width = bitmap.width
        val luma = ByteArray(columns * rows)
        val band = IntArray(width * cell)
        val sums = LongArray(columns)
        for (row in 0 until rows) {
            val top = row * cell
            val height = minOf(cell, bitmap.height - top)
            bitmap.getPixels(band, 0, width, 0, top, width, height)
            sums.fill(0L)
            for (y in 0 until height) {
                val offset = y * width
                for (x in 0 until width) {
                    val color = band[offset + x]
                    sums[x / cell] += (
                        (77 * ((color shr 16) and 0xFF) +
                            150 * ((color shr 8) and 0xFF) +
                            29 * (color and 0xFF)) shr 8
                        ).toLong()
                }
            }
            for (column in 0 until columns) {
                val pixels = minOf(cell, width - column * cell) * height
                luma[row * columns + column] = (sums[column] / pixels).toByte()
            }
        }
        return luma
    }

    /** One finger's straight path, from (`xs`, `ys`) to (`xe`, `ye`). */
    private class Contact(val xs: Int, val ys: Int, val xe: Int, val ye: Int) {
        fun at(t: Float): Pair<Float, Float> = Pair(xs + (xe - xs) * t, ys + (ye - ys) * t)
    }

    /**
     * Both fingers down, `steps` interleaved moves along their paths, both fingers up.
     *
     * The shape the rooted `sendevent` sweep writes as raw slots, built here as `MotionEvent`s the
     * platform's gesture detectors read: `ACTION_DOWN` for the first pointer, `ACTION_POINTER_DOWN`
     * for the second, `ACTION_MOVE` carrying both, then `ACTION_POINTER_UP` and `ACTION_UP`. Event
     * times are stated rather than observed, as [injectDoubleTap]'s are, and the sleep between moves
     * is the gesture's own duration, not a wait on any condition. Stops at the first rejected event
     * and lifts whatever is down, so a refused gesture never leaves a finger on the screen.
     */
    private fun injectTwoFinger(first: Contact, second: Contact, durationMs: Long, steps: Int): Boolean {
        val automation = InstrumentationRegistry.getInstrumentation().uiAutomation
        val down = SystemClock.uptimeMillis()
        val stepMs = durationMs / steps
        var now = down
        fun send(action: Int, pointers: Int, t: Float): Boolean =
            injectPointers(automation, action, down, now, listOf(first.at(t), second.at(t)).take(pointers))
        if (!send(MotionEvent.ACTION_DOWN, 1, 0f)) return false
        val secondDown = MotionEvent.ACTION_POINTER_DOWN or (1 shl MotionEvent.ACTION_POINTER_INDEX_SHIFT)
        if (!send(secondDown, 2, 0f)) {
            send(MotionEvent.ACTION_CANCEL, 1, 0f)
            return false
        }
        var t = 0f
        for (k in 1..steps) {
            SystemClock.sleep(stepMs)
            now += stepMs
            t = k.toFloat() / steps
            if (!send(MotionEvent.ACTION_MOVE, 2, t)) {
                send(MotionEvent.ACTION_CANCEL, 2, t)
                return false
            }
        }
        val secondUp = MotionEvent.ACTION_POINTER_UP or (1 shl MotionEvent.ACTION_POINTER_INDEX_SHIFT)
        if (!send(secondUp, 2, t)) {
            // Both pointers are still down, so a one-pointer ACTION_UP would be an inconsistent
            // stream the dispatcher drops; cancel both instead.
            send(MotionEvent.ACTION_CANCEL, 2, t)
            return false
        }
        return send(MotionEvent.ACTION_UP, 1, t)
    }

    /** One multi-pointer touchscreen event; pointer ids are the list's indices. */
    private fun injectPointers(
        automation: UiAutomation,
        action: Int,
        downTime: Long,
        eventTime: Long,
        points: List<Pair<Float, Float>>,
    ): Boolean {
        val properties = Array(points.size) { i ->
            MotionEvent.PointerProperties().apply {
                id = i
                toolType = MotionEvent.TOOL_TYPE_FINGER
            }
        }
        val coords = Array(points.size) { i ->
            MotionEvent.PointerCoords().apply {
                x = points[i].first
                y = points[i].second
                pressure = 1f
                size = 1f
            }
        }
        val event = MotionEvent.obtain(
            downTime, eventTime, action, points.size, properties, coords,
            0, 0, 1f, 1f, 0, 0, InputDevice.SOURCE_TOUCHSCREEN, 0,
        )
        return try {
            // Synchronous for the reason [inject] gives: a move must not overtake the down it follows.
            automation.injectInputEvent(event, true)
        } finally {
            event.recycle()
        }
    }

    /**
     * Enter text into the field holding input focus, for what `adb shell input text` cannot carry.
     *
     * `input` maps each character to key events through the virtual keyboard's character map, which
     * has no key for a non-ASCII character. `ACTION_SET_TEXT` hands the field its whole new value, so
     * no key map is involved, and it needs no IME installed or switched — a device-wide setting a test
     * tool should not touch. The action replaces the content where typing inserts, so the new value is
     * built here from the field's current text and selection, then the caret is put back after the
     * inserted text. It reaches the field directly and exercises no IME; that is the accepted limit.
     *
     * A password field is refused rather than attempted: its accessibility text is masked or absent, so
     * nothing here can tell what the action would overwrite. So is a field without the action. Each
     * refusal is a non-200 the host fails the step on, and no reply ever quotes the text.
     */
    private fun respondType(
        out: OutputStream,
        device: UiDevice,
        readMark: ReadMark,
        target: String,
        encoded: String,
    ) {
        val text = decodeText(encoded)
            ?: return respond(out, BAD_REQUEST, TEXT, "body is not base64\n".bytes())
        // The new value is built from this read and replaces the whole field, so a read older than the
        // previous step's text would erase that text. The host's `since` mark predates that step, so
        // an event newer than it proves the app has started publishing the text; idle then lets the
        // publishing finish, and the `refresh` in `awaitInputFocus` keeps a cached node from answering.
        awaitTextScreen("type", device, readMark, target)
        val field = awaitInputFocus()
            ?: return respond(out, STALE_STATUS, TEXT, "no field holds input focus\n".bytes())
        val refusal = when {
            field.isPassword -> "the focused field is a password field\n"
            !field.isEditable ->
                "the focused node (${field.className} in ${field.packageName}) is not editable\n"
            AccessibilityNodeInfo.AccessibilityAction.ACTION_SET_TEXT !in field.actionList ->
                "the focused field does not accept ACTION_SET_TEXT\n"
            else -> null
        }
        if (refusal != null) return respond(out, UNPROCESSABLE_STATUS, TEXT, refusal.bytes())
        // An empty field can report its hint as its text; that hint must not end up in the value.
        val current = if (field.isShowingHintText) "" else field.text?.toString().orEmpty()
        // -1 is the platform's "no selection known", so such a field appends.
        val anchor = field.textSelectionStart.takeIf { it in 0..current.length } ?: current.length
        val focus = field.textSelectionEnd.takeIf { it in 0..current.length } ?: anchor
        val from = minOf(anchor, focus)
        val updated = current.substring(0, from) + text + current.substring(maxOf(anchor, focus))
        val set = field.performAction(
            AccessibilityNodeInfo.ACTION_SET_TEXT,
            Bundle().apply {
                putCharSequence(AccessibilityNodeInfo.ACTION_ARGUMENT_SET_TEXT_CHARSEQUENCE, updated)
            },
        )
        if (!set) return respond(out, INJECT_FAILED_STATUS, TEXT, "ACTION_SET_TEXT was rejected\n".bytes())
        val caret = from + text.length
        // The action leaves the caret at the end, so only an insertion before the end needs moving it.
        // The text is in by now, so a refused move is logged rather than reported as a failed entry.
        if (caret != updated.length && !setCaret(field, caret)) {
            Log.w(TAG, "the field refused ACTION_SET_SELECTION; its caret stays at the end")
        }
        respond(out, "200 OK", TEXT, "typed\n".bytes())
    }

    /** A text entry's body, or null when it is not base64. The text is never logged. */
    private fun decodeText(encoded: String): String? = try {
        String(Base64.decode(encoded, Base64.NO_WRAP), StandardCharsets.UTF_8)
    } catch (e: IllegalArgumentException) {
        Log.w(TAG, "a text entry body was not base64", e)
        null
    }

    /** The wait both text endpoints open with: an event newer than `since`, then idle. */
    private fun awaitTextScreen(label: String, device: UiDevice, readMark: ReadMark, target: String) {
        val budget = WaitBudget(label, device, budgetOf(target), IDLE_WAIT_MS)
        budget.awaitIdle()
        sinceOf(target)?.let {
            readMark.awaitPostdate(it, POSTDATE_BUDGET_MS)
            budget.lap("postdate")
            budget.awaitIdle()
        }
        budget.report()
    }

    /**
     * Type text into the focused field as key events, the ones `adb shell input text` would send
     * (BE-0548), then say whether the field published the change.
     *
     * Both routes build the events from the virtual keyboard's character map, so password fields, key
     * listeners and IMEs see what they see today; this one only spares the two processes `input text`
     * starts. A character the map has no key for yields no events, and nothing is injected.
     *
     * The confirmation waits for idle first, because toolkits publish a text change at different times:
     * a View field while it handles the key, a Compose field from a later semantics pass. The reply
     * names the newest `TYPE_VIEW_TEXT_CHANGED` after the last key-down, and carries no header when
     * none came. The value is never compared: filters, formatters and masking all reshape it, and the
     * scenario's own assertion judges it.
     */
    private fun respondKeys(
        out: OutputStream,
        device: UiDevice,
        readMark: ReadMark,
        target: String,
        encoded: String,
    ) {
        val text = decodeText(encoded)
            ?: return respond(out, BAD_REQUEST, TEXT, "body is not base64\n".bytes())
        awaitTextScreen("keys", device, readMark, target)
        val field = awaitInputFocus()
            ?: return respond(out, STALE_STATUS, TEXT, "no field holds input focus\n".bytes())
        // A view can take key events without reporting itself editable. Its publish cannot be awaited
        // here, so say nothing was injected and leave the entry to the host's `input text`.
        if (!field.isEditable) {
            val held = "${field.className} in ${field.packageName}"
            return respond(out, NOT_EDITABLE_STATUS, TEXT, "the focused node ($held) is not editable\n".bytes())
        }
        if (text.isNotEmpty()) awaitInputMethodWindow()
        val events: Array<KeyEvent>? = if (text.isEmpty()) {
            emptyArray()
        } else {
            KeyCharacterMap.load(KeyCharacterMap.VIRTUAL_KEYBOARD).getEvents(text.toCharArray())
        }
        if (events == null || (events.isEmpty() && text.isNotEmpty())) {
            return respond(out, UNPROCESSABLE_STATUS, TEXT, "the text holds a character with no key\n".bytes())
        }
        val lastKeyDown = injectKeys(events)
            ?: return respond(out, INJECT_FAILED_STATUS, TEXT, "a key was rejected by the platform\n".bytes())
        // Idle is judged by the last event delivered, so on a screen quiet until now it would be reported
        // before the keys' own events arrive. Wait for one of those first.
        readMark.awaitPostdate(lastKeyDown.toDouble(), ACT_PUBLISH_BUDGET_MS)
        val budget = WaitBudget("keys landed", device, KEYS_IDLE_BUDGET_MS, IDLE_WAIT_MS)
        budget.awaitIdle()
        budget.report()
        val changed = readMark.lastTextChange(field.windowId)
        // A wait that ran out its budget never saw idle, so the newest change may cover a prefix only.
        val header =
            if (!budget.spent() && events.isNotEmpty() && changed > lastKeyDown) {
                mapOf(ACT_PUBLISH_HEADER to changed.toString())
            } else {
                emptyMap()
            }
        respond(out, "200 OK", TEXT, "typed\n".bytes(), header)
    }

    /**
     * Inject `events` as a keyboard would, each stamped with its own time; the last key-down's time,
     * or null once the platform rejects one (the keys before it may have landed).
     */
    private fun injectKeys(events: Array<KeyEvent>): Long? {
        val automation = InstrumentationRegistry.getInstrumentation().uiAutomation
        val downTimes = HashMap<Int, Long>()
        var lastKeyDown = SystemClock.uptimeMillis()
        for (event in events) {
            val now = SystemClock.uptimeMillis()
            if (event.action == KeyEvent.ACTION_DOWN) {
                downTimes[event.keyCode] = now
                lastKeyDown = now
            }
            val stamped = KeyEvent(
                downTimes[event.keyCode] ?: now, now, event.action, event.keyCode, event.repeatCount,
                event.metaState, event.deviceId, event.scanCode, event.flags, InputDevice.SOURCE_KEYBOARD,
            )
            // Synchronous for the reason [inject] gives: a key must not overtake the one before it.
            if (!automation.injectInputEvent(stamped, true)) return null
        }
        return lastKeyDown
    }

    /**
     * Wait for the input method's window to exist, so the first key does not reach a field whose input
     * connection is still binding.
     *
     * Focus is judged from the application window alone, so it can be answered before the keyboard is
     * up; a key sent then may take a different path than the ones after it and be overtaken (CI typed
     * `hello` and read back `ehllo`). A mitigation of that unproven cause: a window being present is
     * the closest signal this API gives that the connection is bound. When none appears within
     * [IME_WINDOW_BUDGET_MS] (a hardware-keyboard setup shows no soft keyboard) typing goes ahead as
     * before, so a missing input method never hangs the step.
     *
     * Known limit: any input-method window satisfies it, so with the keyboard already up (a second
     * field on the same screen) it returns at once and does not cover a connection rebinding to a
     * new field. Only the cold-keyboard case is addressed.
     */
    private fun awaitInputMethodWindow() {
        val automation = InstrumentationRegistry.getInstrumentation().uiAutomation
        val deadline = SystemClock.uptimeMillis() + IME_WINDOW_BUDGET_MS
        while (true) {
            if (automation.windows.any { it.type == AccessibilityWindowInfo.TYPE_INPUT_METHOD }) return
            if (SystemClock.uptimeMillis() >= deadline) {
                Log.w(TAG, "no input method window within ${IME_WINDOW_BUDGET_MS}ms; typing anyway")
                return
            }
            SystemClock.sleep(FOCUS_POLL_MS)
        }
    }

    /**
     * The freshly read node holding input focus, once [InputFocus.holdsTextEntry] accepts it; at the
     * deadline, a non-editable holder for the caller to refuse by name, or null.
     *
     * Waiting for such a node rather than any node: a tap's focus arrives after the tap, so until then
     * the cache can still name the node from before it, which is often the previous text field. That
     * field is editable too, so only its focus state tells the two apart, and it is never returned:
     * `/type` would overwrite it, since `ACTION_SET_TEXT` needs no focus.
     */
    private fun awaitInputFocus(): AccessibilityNodeInfo? {
        val automation = InstrumentationRegistry.getInstrumentation().uiAutomation
        val deadline = SystemClock.uptimeMillis() + FOCUS_BUDGET_MS
        while (true) {
            val node = automation.findFocus(AccessibilityNodeInfo.FOCUS_INPUT)
            if (node != null && node.refresh() &&
                InputFocus.holdsTextEntry(node.isEditable, node.isFocused)
            ) {
                return node
            }
            focusInTopApplicationWindow(automation)?.let { return it }
            if (SystemClock.uptimeMillis() >= deadline) {
                val windows = automation.windows.joinToString {
                    "${it.root?.packageName}(type=${it.type} active=${it.isActive} focused=${it.isFocused})"
                }
                val named = node?.let {
                    "${it.className} in ${it.packageName} (editable=${it.isEditable} focused=${it.isFocused})"
                } ?: "nothing"
                Log.w(
                    TAG,
                    "no focused editable node held input focus; the cache named $named; " +
                        "windows, front to back: $windows",
                )
                return node?.takeUnless { it.isEditable }
            }
            SystemClock.sleep(FOCUS_POLL_MS)
        }
    }

    /**
     * The editable, focused node in the frontmost application window.
     *
     * `UiAutomation.findFocus` searches the *active* window, and while the soft keyboard comes up that
     * can be the keyboard's own: CI saw a `FrameLayout` in `com.google.android.inputmethod.latin`
     * answer for seconds after the keyboard had opened on the field. Asking the frontmost application
     * window skips the keyboard, and a dialog is an application window too, so a field left focused
     * beneath one is never typed into.
     */
    private fun focusInTopApplicationWindow(automation: UiAutomation): AccessibilityNodeInfo? {
        val window = automation.windows.firstOrNull {
            it.type == AccessibilityWindowInfo.TYPE_APPLICATION
        } ?: return null
        val root = window.root ?: return null
        root.findFocus(AccessibilityNodeInfo.FOCUS_INPUT)?.let { node ->
            if (node.refresh() && InputFocus.holdsTextEntry(node.isEditable, node.isFocused)) return node
        }
        return focusedEditableIn(root)
    }

    /**
     * The editable node under [root] that reports itself focused, read fresh from the app.
     *
     * `findFocus` answers from the accessibility cache, which keeps one input-focus position for all
     * windows and moves it only on a focus event. CI saw that position stay on a node that was not the
     * field for the whole focus budget, while the field held focus and the keyboard was open on it
     * (#2385), so every retry got the same stale answer. `refresh` fetches each node's state from the
     * app's own process, so this walk sees the field's focus whatever the cache holds.
     */
    private fun focusedEditableIn(root: AccessibilityNodeInfo): AccessibilityNodeInfo? {
        val pending = ArrayDeque<AccessibilityNodeInfo>().apply { add(root) }
        var visited = 0
        while (pending.isNotEmpty() && visited < FOCUS_WALK_LIMIT) {
            val node = pending.removeFirst()
            visited++
            if (!node.refresh()) continue
            if (InputFocus.holdsTextEntry(node.isEditable, node.isFocused)) return node
            for (i in 0 until node.childCount) node.getChild(i)?.let(pending::addLast)
        }
        return null
    }

    private fun setCaret(field: AccessibilityNodeInfo, caret: Int): Boolean =
        field.performAction(
            AccessibilityNodeInfo.ACTION_SET_SELECTION,
            Bundle().apply {
                putInt(AccessibilityNodeInfo.ACTION_ARGUMENT_SELECTION_START_INT, caret)
                putInt(AccessibilityNodeInfo.ACTION_ARGUMENT_SELECTION_END_INT, caret)
            },
        )

    /**
     * Answer a gesture that landed: its publish confirmation, and the caught-up tree when there is one.
     *
     * The tree rides along only where the publish was confirmed (BE-0407 unit 19). That is the whole
     * safety argument: a confirmed publish means an accessibility event postdates the injection, so a
     * dump taken now cannot describe the pre-gesture screen — the same claim [publishHeader] already
     * licenses the host to skip its read-lag barrier on. Unconfirmed, the dump could be the old
     * screen, and handing one over would turn a barrier the host still arms into a stale tree it
     * trusts. So an unconfirmed gesture answers exactly as it did before this unit.
     *
     * The saving is a whole round trip: the host's own `_settle` opens with a read it can now skip,
     * measured by the investigation at 400-600ms on this backend.
     *
     * A host that says `tree=0` gets the bare `ok` instead, and the dump is never taken. That is the
     * `nativeZ` target's case: the reply cannot carry that reading, so a tree it seeded would report
     * every position as absent, and building one anyway would spend a settled dump per gesture on a
     * body the host discards.
     */
    private fun respondLanded(
        out: OutputStream,
        device: UiDevice,
        readMark: ReadMark,
        injectedAt: Long,
        wantTree: Boolean,
        traverse: Boolean,
        idleCapMs: Long,
    ) {
        val published = publishHeader(readMark, injectedAt)
        if (published.isEmpty() || !wantTree) return respond(out, "200 OK", TEXT, "ok\n".bytes())
        // Snapshot before the settle, for the reason [respondSource] states at length: the mark must
        // never outrun the body it is stamped on, or a stale tree would certify as caught up.
        val mark = readMark.current()
        val budget = WaitBudget("act tree", device, ACT_TREE_BUDGET_MS, idleCapMs)
        val dump = settledDump(device, budget, traverse)
        budget.report()
        respond(
            out,
            "200 OK",
            "application/xml; charset=utf-8",
            dump.xml,
            published + (READ_MARK_HEADER to mark.toString()) + dump.headers(),
        )
    }

    /**
     * [ACT_PUBLISH_HEADER] naming the event that postdates `injectedAt`, or no header when none came.
     *
     * The question the host cannot answer for itself: *has the gesture just injected already reached
     * the accessibility tree?* Answering it here is the point — this session is already observing the
     * event stream the answer lives in ([ReadMark]), where the host can only infer it by re-reading
     * trees a round trip away. A host told "yes" needs no read-lag barrier for this gesture at all;
     * one told nothing arms it exactly as before (BE-0339 Unit 5).
     *
     * Absence is the honest answer for both causes it cannot separate — a gesture that published
     * nothing because it moved no frame, and one whose publish outran [ACT_PUBLISH_BUDGET_MS] — and
     * it is also what an older server without this header returns, so the host needs no version
     * negotiation to read it: a header is a confirmation and nothing else is.
     *
     * `injectedAt` is taken *before* the injection, not after, which is the same mark the host's own
     * barrier anchors on (`AdbDriver._capture_mark`, BE-0332 Unit 3) and confirms the same thing it
     * does: an accessibility event postdates the gesture, not that the particular property a step
     * reads has been republished. Taking it after would drop an event a still-running injection
     * already published — a press-and-hold occupies its whole duration inside the call — and report
     * unconfirmed for a gesture that had in fact landed.
     */
    private fun publishHeader(readMark: ReadMark, injectedAt: Long): Map<String, String> {
        readMark.awaitPostdate(injectedAt.toDouble(), ACT_PUBLISH_BUDGET_MS)
        val published = readMark.current()
        return if (published > injectedAt) mapOf(ACT_PUBLISH_HEADER to published.toString()) else emptyMap()
    }

    /**
     * Two taps whose separation is *stated*, not hoped for — the whole reason this gesture is here.
     *
     * Every earlier recipe left the inter-tap gap to something incidental and bet it would land inside
     * the platform's double-tap window: `input tap ; input tap` paid a JVM startup between the taps
     * (BE-0210), the rooted `sendevent` sequence pays five process spawns (BE-0208), and two
     * [UiDevice.click] calls pay `click`'s internal settle. All three pass on a fast host and fail on a
     * loaded one, which is the shape of a flake rather than a bug — the CI emulator failed with the
     * touches visibly landing and the app treating them as two single taps.
     *
     * Building the events here fixes that: [MotionEvent.getEventTime] is what the platform's detector
     * measures, and these timestamps are chosen rather than observed. The sleep is not a wait for a
     * condition — nothing is being polled — it is the gesture's own duration, the same way a long
     * press holds for the duration it was asked for; it keeps the real interval and the stamped one
     * honest for a detector that consults either.
     *
     * Returns true only when both contacts were accepted by the platform; see [respondAct]'s `landed`
     * check.
     */
    private fun injectDoubleTap(x: Int, y: Int): Boolean {
        val automation = InstrumentationRegistry.getInstrumentation().uiAutomation
        val first = SystemClock.uptimeMillis()
        val firstOk = injectTap(automation, first, x, y)
        SystemClock.sleep(TAP_HOLD_MS + INTER_TAP_MS)
        val secondOk = injectTap(automation, first + TAP_HOLD_MS + INTER_TAP_MS, x, y)
        return firstOk && secondOk
    }

    /** One down/up contact at `x`,`y`, stamped from `downTime` and held for [TAP_HOLD_MS]. */
    private fun injectTap(automation: UiAutomation, downTime: Long, x: Int, y: Int): Boolean {
        val down = inject(automation, MotionEvent.ACTION_DOWN, downTime, downTime, x, y)
        val up = inject(automation, MotionEvent.ACTION_UP, downTime, downTime + TAP_HOLD_MS, x, y)
        return down && up
    }

    private fun inject(
        automation: UiAutomation,
        action: Int,
        downTime: Long,
        eventTime: Long,
        x: Int,
        y: Int,
    ): Boolean {
        val event = MotionEvent.obtain(downTime, eventTime, action, x.toFloat(), y.toFloat(), 0)
        event.source = InputDevice.SOURCE_TOUCHSCREEN
        return try {
            // Synchronous: the call returns once the event has been dispatched, so the second contact
            // cannot overtake the first and invert the pair the detector is trying to read.
            automation.injectInputEvent(event, true)
        } finally {
            event.recycle()
        }
    }

    /**
     * Every app-window node in `xml` whose four identity fields equal `want`, in document order, as
     * `[left, top, right, bottom]`.
     *
     * Bounds come from this dump, not from the host's, so the gesture lands where the element is now.
     * `dumpWindowHierarchy` emits one top-level `<node>` per window; a SystemUI window (and everything
     * under it) is skipped, the same filter the host applies before it counts matches
     * (`narrowed_root`) — without it, an unlabeled Compose node whose identity happens to
     * collide with an equally bare SystemUI container (empty `resource-id`/`content-desc`/`text`, a
     * generic `class`) would count nodes here that the host's narrowed copy never saw, so `count`
     * never agrees and every such gesture answers stale on every attempt.
     */
    private fun matchingBounds(xml: ByteArray, want: List<String>): List<Rect> {
        val found = mutableListOf<Rect>()
        forEachNode(xml) { parser, _, decor ->
            if (decor) return@forEachNode
            val have = IDENTITY_FIELDS.map { parser.getAttributeValue(null, it.second) ?: "" }
            if (have == want) parseBounds(parser.getAttributeValue(null, "bounds"))?.let(found::add)
        }
        return found
    }

    /** Call `visit` on each `<node>` of `xml`, with its depth and whether SystemUI's windows hold it. */
    private fun forEachNode(xml: ByteArray, visit: (XmlPullParser, Int, Boolean) -> Unit) {
        val parser = Xml.newPullParser()
        parser.setInput(xml.inputStream(), "UTF-8")
        var nodeDepth = 0
        var decorNodeDepth: Int? = null
        while (parser.next() != XmlPullParser.END_DOCUMENT) {
            when (parser.eventType) {
                XmlPullParser.START_TAG -> {
                    if (parser.name != "node") continue
                    nodeDepth++
                    if (nodeDepth == 1) {
                        val pkg = parser.getAttributeValue(null, "package")
                        if (pkg != null && pkg in SYSTEM_DECOR_PACKAGES) decorNodeDepth = nodeDepth
                    }
                    visit(parser, nodeDepth, decorNodeDepth != null)
                }
                XmlPullParser.END_TAG -> {
                    if (parser.name != "node") continue
                    if (decorNodeDepth == nodeDepth) decorNodeDepth = null
                    nodeDepth--
                }
            }
        }
    }

    /** `[l,t][r,b]` as a [Rect], or null when the attribute is missing or malformed. */
    private fun parseBounds(raw: String?): Rect? {
        val nums = Regex("-?\\d+").findAll(raw ?: "").map { it.value.toInt() }.toList()
        return if (nums.size == 4) Rect(nums[0], nums[1], nums[2], nums[3]) else null
    }

    private fun String.bytes(): ByteArray = toByteArray(StandardCharsets.UTF_8)

    private fun respondSource(out: OutputStream, device: UiDevice, readMark: ReadMark, target: String) {
        val since = sinceOf(target)
        // dumpWindowHierarchy traverses every window, so this XML also carries the SystemUI status
        // bar (clock, wifi, battery, notification icons — 29 nodes) that the platform `uiautomator
        // dump` omits by scoping to the active window. `parse_hierarchy` parses the format unchanged.
        val budget = WaitBudget("source", device, budgetOf(target), idleCapOf(target))
        budget.awaitIdle()
        if (since != null) {
            // The mark-anchored barrier (BE-0332 Unit 4): block until an accessibility event postdates
            // the mark the host took before its gesture, then drain any it triggered. A genuine
            // condition wait — it releases the instant such an event arrives, and the budget only caps
            // a lag that never comes (never a fixed sleep — Bajutsu determinism). On expiry the latest
            // tree is dumped anyway, carrying its own (still-stale) mark for the host to judge.
            readMark.awaitPostdate(since, POSTDATE_BUDGET_MS)
            budget.lap("postdate")
            budget.awaitIdle()
        }
        // Snapshot the read mark *before* the settle: the invariant the host relies on is
        // `mark > actuation_mark` ⟹ body is post-gesture, and that holds only when the body is at
        // least as fresh as the mark. `settledDump` returns its *last* dump, so any event landing
        // during the settle only makes the body fresher than this mark — the mark still *undercounts*
        // events relative to the body, and the host waits for a fresher read rather than trusting a
        // stale one. Reading the mark after the settle would instead let such an event push the mark
        // above the body's freshness, certifying a stale tree as caught up. In the mark path
        // `awaitPostdate` has already advanced `current()` past `since`, so this undercount never
        // drops the mark back below the actuation it must clear.
        val mark = readMark.current()
        val dump = settledDump(device, budget, readsByTraversal(target))
        budget.report()
        val headers = mutableMapOf(READ_MARK_HEADER to mark.toString())
        headers.putAll(dump.headers())
        // Only when the host asked, like `nativeZ` below: the records serve a verification run, and
        // the log alone runs to kilobytes that no driver read parses. Taken after the settle, unlike
        // the read mark: they describe what reached the cache up to the served body, and an event
        // counted past it only makes a verification read stricter.
        if (paramOf(target, "events") == "1") {
            headers[EVICT_MARK_HEADER] = readMark.evictionsHeader()
            headers[EVENT_LOG_HEADER] = readMark.eventLogHeader()
        }
        // Only when the host asked (BE-0407 unit 18). The walk covers every node on every read —
        // 20-100ms — and answers nothing at all for an app that opted no view into `nativeZ`, which
        // is every app but the ones BE-0355 was built for. The host asks on behalf of a target that
        // says so in its own config, so the cost lands on the runs that read the value and on no
        // others; an older host that never sends the parameter simply stops paying for a reading it
        // was already discarding.
        if (paramOf(target, "nativeZ") == "1") {
            nativeZHeader(device)?.let { headers[NATIVE_Z_HEADER] = it }
        }
        respond(
            out,
            "200 OK",
            "application/xml; charset=utf-8",
            dump.xml,
            headers,
        )
    }

    /**
     * The `nativeZ` each opted-in view reports, as a header value the XML body stays untouched by.
     *
     * `dumpWindowHierarchy` serializes in one platform call and hands out no per-node
     * [AccessibilityNodeInfo] to refresh, so the values come from a second walk. That walk covers the
     * active window while the body spans every window, so the two disagree on both length and
     * offset — a value keyed by document-order position would land on the wrong node (BE-0355 Unit 0
     * measured the gap at 28 nodes on a plain showcase screen). Each value is therefore keyed by what
     * the host can recompute from the `<node>` it is reading: bounds, class, package, and the
     * occurrence index among nodes agreeing on all three. The bounds half of that key must be the
     * screen-clipped rect [AccessibilityNodeInfoDumper] itself writes to the `bounds` attribute
     * (`AccessibilityNodeInfoHelper.getVisibleBoundsInScreen`'s node-rect-intersected-with-display
     * behavior), not the raw [AccessibilityNodeInfo.getBoundsInScreen] — a node hanging past the
     * display edge would otherwise key on a rect the host never recomputes, silently reporting no
     * position for exactly the clipped/occluded layouts an investigator opens the evidence for. This
     * walk only reproduces the display-edge half of that clipping, not clipping by an ancestor's own
     * bounds (e.g. a node inside a smaller scrollable container that never reaches the screen edge) —
     * a narrower gap than the one this closes, left beside the multi-window limitation already
     * recorded in `_native_z_key`'s docstring on the host.
     *
     * Only nodes whose own [AccessibilityNodeInfo.getAvailableExtraData] already lists the key are
     * asked for a value; the walk itself still runs over every node on every read, so it is not
     * bounded to opted-in apps the way the per-node check alone would suggest.
     */
    private fun nativeZHeader(device: UiDevice): String? =
        try {
            nativeZHeaderOrThrow(device)
        } catch (e: Exception) {
            // A node can go stale mid-walk (the live tree this runs against right after
            // `settledDump` is not guaranteed frozen), and this diagnostic reading rides on
            // `/source`'s own response — a fault here must degrade to the same honest absence a
            // non-cooperating app reports, not cost the caller the hierarchy read it actually
            // depends on.
            Log.w(TAG, "nativeZ walk failed; reporting no positions for this read", e)
            null
        }

    private fun nativeZHeaderOrThrow(device: UiDevice): String? {
        val root = InstrumentationRegistry.getInstrumentation().uiAutomation.rootInActiveWindow
            ?: return null
        val display = Rect(0, 0, device.displayWidth, device.displayHeight)
        val seen = mutableMapOf<String, Int>()
        val parts = mutableListOf<String>()
        fun visit(node: AccessibilityNodeInfo?) {
            if (node == null) return
            val bounds = Rect().also { node.getBoundsInScreen(it) }
            // `Rect.intersect` leaves a fully off-screen rect unchanged rather than collapsing it
            // to empty, matching `getVisibleBoundsInScreen`'s own behavior — the dumped body keys
            // such a node on its raw (off-screen) rect too, so this stays consistent with it.
            bounds.intersect(display)
            val key = "${bounds.left},${bounds.top},${bounds.right},${bounds.bottom}" +
                "|${node.className ?: ""}|${node.packageName ?: ""}"
            val occurrence = seen.getOrDefault(key, 0)
            seen[key] = occurrence + 1
            if (node.availableExtraData.orEmpty().contains(NATIVE_Z_KEY)) {
                // An opted-in view can answer either way: the app-side library sets the value while
                // the node is being built, and a view that instead overrides the platform's
                // on-demand callback answers only when asked. Read the value already here first, so
                // the common case costs no round trip, and ask only when it is absent.
                var z = node.extras.getFloat(NATIVE_Z_KEY, Float.NaN)
                if (z.isNaN() && node.refreshWithExtraData(NATIVE_Z_KEY, Bundle())) {
                    z = node.extras.getFloat(NATIVE_Z_KEY, Float.NaN)
                }
                if (!z.isNaN()) parts.add("$key|$occurrence=$z")
            }
            for (i in 0 until node.childCount) visit(node.getChild(i))
        }
        visit(root)
        if (parts.isEmpty()) return null
        val header = parts.joinToString(";")
        // A header field is not a body: past a few hundred views the value outgrows what an HTTP
        // header should carry, and `nativeZ` is diagnostic — dropping it costs a reading, while
        // truncating it would hand some node another's.
        return if (header.length > NATIVE_Z_HEADER_MAX) null else header
    }

    /**
     * Re-dump across [UiDevice.waitForIdle] until two consecutive `read()`s agree per `sameAs`, or
     * [SETTLE_DUMPS] is reached. [settledDump] and [settledActBounds] both close *tearing* this way —
     * the window where Android has republished some node bounds but not the rest, so a lone dump
     * captures a half-updated tree — and differ only in what they read and how they compare it.
     *
     * This does **not** decide *staleness* (whether the read postdates a gesture); that is the mark
     * gate's job (BE-0332 Units 3 and 4), which runs in [respondSource]/[respondAct] before either calls
     * in here. `read`/`sameAs` must stay scoped to wholeness only — folding a freshness/mark check into
     * either would blur that split; the mark check belongs in the caller, before `settled` is invoked,
     * as both callers already do. `waitForIdle` alone is the mechanism this timing class distrusts (it
     * can look idle between two node republishes), which is why the barrier is two agreeing reads, not
     * one idle. Bounded and condition-driven (settle, not a fixed sleep — Bajutsu determinism); a read
     * that never settles (an animation) costs at most [SETTLE_DUMPS] reads and returns the last one.
     * `closed` is whether the pair in hand agreed per `sameAs`, or failing that per `steady`, so the
     * host can tell a tree still moving from a settled one (BE-0505).
     */
    private fun <T> settled(
        budget: WaitBudget,
        label: String,
        read: () -> T,
        sameAs: (T, T) -> Boolean,
        steady: (T, T) -> Boolean = sameAs,
    ): Settle<T> {
        var held = false
        var compared: T? = null
        budget.capDumpWaits()
        var previous = read()
        budget.lap("dump")
        repeat(SETTLE_DUMPS - 1) {
            // The tree in hand is the honest answer once the budget is gone: the host's own condition
            // wait reads again, and its timeout is what a late answer would otherwise lose to.
            if (budget.spent()) {
                Log.d(TAG, "$label stopped settling when its wait budget ran out")
                return Settle(previous, closed = held, before = compared)
            }
            budget.awaitIdle()
            // Drop the platform's node cache before the re-read (BE-0490), so the pair that closes the
            // settle is a re-fetched tree rather than two serializations of one pinned cache: the cache
            // evicts a node only when an accessibility event names it, and a view whose reported state
            // changes without notifying accessibility leaves its cached node in place. After the idle
            // wait, so the re-fetch reads a tree already declared quiet. Unconditional, even on a spent
            // budget: the read below runs either way, and a re-read the drop did not precede could
            // agree with a pinned first read and certify it.
            budget.lap(if (clearAccessibilityCache()) "drop" else "dropFailed")
            budget.capDumpWaits()
            val current = read()
            budget.lap("dump")
            if (sameAs(current, previous)) return Settle(current, closed = true, before = previous)
            held = steady(current, previous)
            compared = previous
            previous = current
        }
        Log.d(TAG, "$label did not settle after $SETTLE_DUMPS dumps")
        return Settle(previous, closed = held, before = compared)
    }

    /**
     * Dump the hierarchy once it has stopped tearing. [respondSource] answers an arbitrary host-side
     * selector, so it cannot narrow the comparison to one target the way [settledActBounds] does; it
     * drops only SystemUI's decor, whose clock and icons change on a quiet app screen (BE-0505). The
     * heads-up banner's place stays in, because the host reads the banner off that decor to decide
     * whether a touch would land on it. The returned body still carries every window.
     *
     * The dumps repeat until the compared nodes agree on every attribute. The verdict the host gets
     * is looser: a pair agreeing on which nodes exist and where counts as closed, so a screen whose
     * text never stops changing (a running timer) is not reported as torn.
     *
     * An unsettled verdict also names where its last pair moved, when [UnsettledFrames] can say so
     * completely (BE-0573). A node outside every named rectangle held still across that pair, which is
     * the same proof the settled verdict rests on, narrowed to the part of the screen a gesture reads.
     */
    private fun settledDump(device: UiDevice, budget: WaitBudget, traverse: Boolean): HierarchySettle {
        var seen: Dump? = null
        val settled = settled(
            budget,
            "hierarchy",
            {
                val xml = dumpHierarchy(device, traverse)
                // A byte-identical dump can only describe the same nodes, so a quiet screen is parsed once.
                seen?.takeIf { it.xml.contentEquals(xml) } ?: Dump(xml, describe(xml)).also { seen = it }
            },
            sameAs = { a, b -> a.nodes != null && (a === b || a.nodes.full == b.nodes?.full) },
            steady = { a, b -> a.nodes != null && a.nodes.places == b.nodes?.places },
        )
        val before = settled.before?.nodes?.places
        val after = settled.value.nodes?.places
        val moved = if (settled.closed || before == null || after == null) null else UnsettledFrames.between(before, after)
        return HierarchySettle(settled.value.xml, settled.closed, moved)
    }

    /** What [settledDump] answers: the body, its verdict, and where an unsettled pair moved, if known. */
    private class HierarchySettle(val xml: ByteArray, val closed: Boolean, val moved: List<Frame>?) {
        /** The verdict headers: [SETTLED_HEADER], plus [UNSETTLED_FRAMES_HEADER] when `moved` is known. */
        fun headers(): Map<String, String> =
            mapOf(SETTLED_HEADER to closed.toString()) +
                (moved?.let { mapOf(UNSETTLED_FRAMES_HEADER to UnsettledFrames.header(it)) } ?: emptyMap())
    }

    /** One dump and what [settledDump] compares of it; `nodes` is null when it would not parse. */
    private class Dump(val xml: ByteArray, val nodes: Nodes?)

    /** The compared nodes: `full` with every attribute, `places` with identity and bounds alone. */
    private class Nodes(val full: List<String>, val places: List<Place>)

    /**
     * Describe every node outside SystemUI's windows, plus the heads-up banner's two nodes inside them.
     *
     * A dump that will not parse describes nothing and so agrees with no other: the reply still goes
     * out, unsettled, and the host's own parse handles the body as it always has.
     */
    private fun describe(xml: ByteArray): Nodes? {
        val full = mutableListOf<String>()
        val places = mutableListOf<Place>()
        try {
            forEachNode(xml) { parser, depth, decor ->
                val id = parser.getAttributeValue(null, "resource-id")
                if (decor && id !in HEADS_UP_IDS) return@forEachNode
                fun attr(name: String) = parser.getAttributeValue(null, name) ?: ""
                val place = Place(depth, IDENTITY_ATTRIBUTES.map(::attr), attr("content-desc"), attr("bounds"))
                places.add(place)
                // The banner's own text and state are the notification's business, not the app tree's.
                full.add(
                    if (decor) {
                        place.toString()
                    } else {
                        (0 until parser.attributeCount).joinToString("\u0000", prefix = "$depth\u0000") {
                            "${parser.getAttributeName(it)}=${parser.getAttributeValue(it)}"
                        }
                    },
                )
            }
        } catch (e: XmlPullParserException) {
            Log.w(TAG, "a dump would not parse; the settle cannot compare it", e)
            return null
        } catch (e: IOException) {
            Log.w(TAG, "a dump would not parse; the settle cannot compare it", e)
            return null
        }
        return Nodes(full, places)
    }

    /**
     * Like [settledDump], but scoped to the identity `/act` has already resolved: settles once two
     * consecutive reads agree on `want`'s matched bounds, rather than on the whole dumped XML.
     *
     * `respondAct` already knows: `want` names the one element it is about to inject a touch into.
     * Comparing only its bounds — instead of the whole tree — means an unrelated node still changing
     * elsewhere on screen (the status bar clock every dump carries, a spinner, a blinking cursor) no
     * longer forces every gesture to pay the full settle budget once the target's own bounds have
     * stopped moving.
     *
     * `read` re-parses [matchingBounds] only when the raw dump actually changed since the last read —
     * a byte-identical dump can only re-derive the same bounds, so the cheap [ByteArray.contentEquals]
     * check skips the [XmlPullParser] walk on a screen that has genuinely gone idle, rather than paying
     * it on every settle attempt.
     */
    private fun settledActBounds(
        device: UiDevice,
        want: List<String>,
        budget: WaitBudget,
        traverse: Boolean,
    ): List<Rect> {
        var seenXml: ByteArray? = null
        var seenBounds = emptyList<Rect>()
        return settled(budget, "act bounds", {
            val xml = dumpHierarchy(device, traverse)
            if (seenXml?.contentEquals(xml) != true) {
                seenBounds = matchingBounds(xml, want)
                seenXml = xml
            }
            seenBounds
        }, sameAs = { a, b -> a == b }).value
    }

    /**
     * Drop this connection's accessibility node cache, on API 34 and above (BE-0490).
     *
     * The same helper, in name and contract, as the codegen target's (`bajutsu/codegen/uiautomator.py`):
     * `UiAutomation.clearCache()` arrived in API 34, and the reflection route below that fails from
     * API 33 under hidden-API restrictions, so below the floor this returns at once and the settle
     * runs exactly as it did before. Never throws: a failed drop costs one read its defense, never
     * the read itself. Returns whether the drop ran, so the settle's lap record says so rather than
     * reporting a drop that threw.
     */
    private fun clearAccessibilityCache(): Boolean {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.UPSIDE_DOWN_CAKE) return false
        return try {
            InstrumentationRegistry.getInstrumentation().uiAutomation.clearCache()
            true
        } catch (e: RuntimeException) {
            Log.w(TAG, "could not clear the accessibility cache", e)
            false
        }
    }

    private fun dumpHierarchy(device: UiDevice, traverse: Boolean): ByteArray =
        ByteArrayOutputStream().also {
            if (traverse) writeTraversedHierarchy(device, it) else device.dumpWindowHierarchy(it)
        }.toByteArray()

    /**
     * Whether this request asked for the direct tree read (BE-0537): `read=traverse`. Anything else,
     * or no parameter, keeps [UiDevice.dumpWindowHierarchy], so an older host reads exactly as before.
     */
    private fun readsByTraversal(target: String): Boolean = paramOf(target, "read") == "traverse"

    /**
     * Write the hierarchy by walking [AccessibilityNodeInfo] directly (BE-0537), producing the XML
     * [UiDevice.dumpWindowHierarchy] writes without that call's two idle waits.
     *
     * The format is the platform dumper's, reproduced from `uiautomator` 2.3.0's
     * `AccessibilityNodeInfoDumper`: the same serializer settings, the same attribute names in the
     * same order, the same set of roots in the same order, the same skipping of invisible children
     * and the same XML-illegal-character replacement. `parse_hierarchy` therefore reads this body
     * unchanged, and the equivalence test compares the elements the host builds from both reads.
     *
     * The walk fetches every child through [childOf] and every window root through [rootOf], the
     * two places the prefetch flags are passed on API 33 and later (BE-0537). [windowRoots] also
     * fetches the active window's root through `rootInActiveWindow`, which takes no flags, and its
     * [HashSet] keeps that instance over [rootOf]'s duplicate; the flags reach that subtree only
     * through [rootOf]'s own call for the same window.
     */
    private fun writeTraversedHierarchy(device: UiDevice, out: OutputStream) {
        val serializer = Xml.newSerializer()
        serializer.setFeature("http://xmlpull.org/v1/doc/features.html#indent-output", true)
        serializer.setOutput(out, "UTF-8")
        serializer.startDocument("UTF-8", true)
        serializer.startTag("", "hierarchy")
        serializer.attribute("", "rotation", device.displayRotation.toString())
        val width = device.displayWidth
        val height = device.displayHeight
        // Drop the node cache before each read on this path (BE-0537), so no node of a read predates
        // the last change. The settle's own drop before every re-read is then redundant here. A
        // no-op below API 34.
        clearAccessibilityCache()
        // Every root is written with index 0, as the platform dumper does; only a child carries its
        // position among its siblings.
        for (root in windowRoots(InstrumentationRegistry.getInstrumentation().uiAutomation)) {
            writeNode(root, serializer, 0, width, height)
        }
        serializer.endTag("", "hierarchy")
        serializer.endDocument()
    }

    /**
     * The roots the platform dumper walks: the active window's, then every window's. It collects them
     * in a default [HashSet] and iterates that, so the order is the set's, not the window list's;
     * the same collection here is what keeps the two bodies' node order equal.
     */
    private fun windowRoots(automation: UiAutomation): Array<AccessibilityNodeInfo> {
        val roots = HashSet<AccessibilityNodeInfo>()
        automation.rootInActiveWindow?.let { roots.add(it) }
        for (window in windowsOf(automation)) {
            val root = rootOf(window)
            if (root == null) {
                Log.w(TAG, "Skipping null root node for window: $window")
            } else {
                roots.add(root)
            }
        }
        return roots.toTypedArray()
    }

    /** Every window on every display from API 30, as the platform dumper lists them. */
    private fun windowsOf(automation: UiAutomation): List<AccessibilityWindowInfo> {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.R) return automation.windows
        val all = automation.windowsOnAllDisplays
        return (0 until all.size()).flatMap { all.valueAt(it) }
    }

    private fun childOf(node: AccessibilityNodeInfo, index: Int): AccessibilityNodeInfo? =
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) node.getChild(index, PREFETCH_FLAGS) else node.getChild(index)

    /** The root of [window], prefetching its subtree from API 33 (BE-0537); plain below. */
    private fun rootOf(window: AccessibilityWindowInfo): AccessibilityNodeInfo? =
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) window.getRoot(PREFETCH_FLAGS) else window.root

    private fun writeNode(node: AccessibilityNodeInfo, serializer: XmlSerializer, index: Int, width: Int, height: Int) {
        serializer.startTag("", "node")
        if (!nafExcludedClass(node) && !nafCheck(node)) serializer.attribute("", "NAF", true.toString())
        serializer.attribute("", "index", index.toString())
        serializer.attribute("", "text", xmlSafe(node.text))
        serializer.attribute("", "resource-id", xmlSafe(node.viewIdResourceName))
        serializer.attribute("", "class", xmlSafe(node.className))
        serializer.attribute("", "package", xmlSafe(node.packageName))
        serializer.attribute("", "content-desc", xmlSafe(node.contentDescription))
        serializer.attribute("", "checkable", node.isCheckable.toString())
        serializer.attribute("", "checked", node.isChecked.toString())
        serializer.attribute("", "clickable", node.isClickable.toString())
        serializer.attribute("", "enabled", node.isEnabled.toString())
        serializer.attribute("", "focusable", node.isFocusable.toString())
        serializer.attribute("", "focused", node.isFocused.toString())
        serializer.attribute("", "scrollable", node.isScrollable.toString())
        serializer.attribute("", "long-clickable", node.isLongClickable.toString())
        serializer.attribute("", "password", node.isPassword.toString())
        serializer.attribute("", "selected", node.isSelected.toString())
        serializer.attribute("", "visible-to-user", node.isVisibleToUser.toString())
        serializer.attribute("", "bounds", visibleBounds(node, width, height).toShortString())
        serializer.attribute("", "drawing-order", node.drawingOrder.toString())
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            serializer.attribute("", "hint", xmlSafe(node.hintText))
        }
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            serializer.attribute("", "display-id", (node.window?.displayId ?: 0).toString())
        }
        for (i in 0 until node.childCount) {
            val child = childOf(node, i)
            if (child == null) {
                Log.i(TAG, "Null child $i/${node.childCount}, parent: $node")
            } else if (child.isVisibleToUser) {
                writeNode(child, serializer, i, width, height)
            } else {
                Log.i(TAG, "Skipping invisible child: $child")
            }
        }
        serializer.endTag("", "node")
    }

    /**
     * The node's screen bounds clipped to the display, then to its window: the platform helper's
     * `getVisibleBoundsInScreen` with its scrollable-ancestor clipping off, which is how the dumper
     * calls it. `Rect.intersect` leaves a rect with no overlap unchanged, as it does there.
     */
    private fun visibleBounds(node: AccessibilityNodeInfo, width: Int, height: Int): Rect {
        val bounds = Rect().also { node.getBoundsInScreen(it) }
        bounds.intersect(Rect(0, 0, width, height))
        node.window?.let { window ->
            bounds.intersect(Rect().also { window.getBoundsInScreen(it) })
        }
        return bounds
    }

    /** The dumper's text rule: null is empty, and characters XML 1.0 forbids become a dot. */
    private fun xmlSafe(value: CharSequence?): String {
        if (value == null) return ""
        val clean = StringBuilder(value.length)
        for (c in value) {
            clean.append(if (isXmlIllegal(c)) '.' else c)
        }
        return clean.toString()
    }

    // The ranges are inclusive, as the 2.3.0 bytecode compares them (`c <= 8` replaces, `c < 1` keeps),
    // not strict as its source comment's W3C ranges would suggest.
    private fun isXmlIllegal(c: Char): Boolean = c.code.let {
        it in 1..8 || it in 11..12 || it in 14..31 || it in 127..132 || it in 134..159 || it in 64976..64991
    }

    /** The dumper's classes whose children routinely carry no text, so a missing label is no defect. */
    private fun nafExcludedClass(node: AccessibilityNodeInfo): Boolean {
        val name = xmlSafe(node.className)
        return NAF_EXCLUDED_CLASSES.any { name.endsWith(it) }
    }

    /**
     * The dumper's "not accessibility friendly" check: a clickable, enabled node with neither text
     * nor description is friendly only when a descendant carries one.
     */
    private fun nafCheck(node: AccessibilityNodeInfo): Boolean {
        val unlabelled = node.isClickable && node.isEnabled &&
            xmlSafe(node.contentDescription).isEmpty() && xmlSafe(node.text).isEmpty()
        return !unlabelled || childNafCheck(node)
    }

    private fun childNafCheck(node: AccessibilityNodeInfo): Boolean {
        for (i in 0 until node.childCount) {
            val child = childOf(node, i) ?: continue
            if (xmlSafe(child.contentDescription).isNotEmpty() || xmlSafe(child.text).isNotEmpty()) return true
            if (childNafCheck(child)) return true
        }
        return false
    }

    private fun respond(
        out: OutputStream,
        status: String,
        contentType: String,
        body: ByteArray,
        extraHeaders: Map<String, String> = emptyMap(),
    ) {
        val header = buildString {
            append("HTTP/1.1 ").append(status).append("\r\n")
            append("Content-Type: ").append(contentType).append("\r\n")
            append("Content-Length: ").append(body.size).append("\r\n")
            for ((name, value) in extraHeaders) append(name).append(": ").append(value).append("\r\n")
            // Signed over the request's nonce, so the host can tell this answer from one made by
            // whatever else might be listening on the port, and from an answer to another request.
            answerNonce?.let { nonce ->
                val code = status.substringBefore(' ').toInt()
                append(ChannelAuth.ANSWER_HEADER).append(": ")
                    .append(ChannelAuth.answerSignature(token, nonce, code, body)).append("\r\n")
            }
            // The connection stays open for the next request on it (BE-0407 unit 21); `Content-Length`
            // above is what lets the client find where this reply ends, so the framing needs nothing
            // more than the header it already sent.
            append("Connection: keep-alive\r\n")
            append("\r\n")
        }
        out.write(header.toByteArray(StandardCharsets.UTF_8))
        out.write(body)
    }

    /**
     * The device-clock time of the most recent accessibility event, with a monitor so a reader can
     * block until an event postdates a requested mark (BE-0332 Unit 4).
     *
     * Beside the mark it keeps two records of the same stream (BE-0490 Unit 3): the newest
     * cache-evicting event per window, and a bounded log of recent event types. Neither feeds a
     * production decision — the settle drops the cache unconditionally — they are what lets a
     * verification run prove its fixture published no evicting event, rather than assume it.
     *
     * Written from the `UiAutomation` callback thread and read from the accept-loop thread; the lock
     * guards every record and the wait/notify, so a waiting reader never misses a wake and a header
     * is built from a snapshot rather than a collection still being written.
     */
    private class ReadMark {
        private val lock = ReentrantLock()
        private val advanced = lock.newCondition()
        // Seeded with the current clock so a read taken before any event still reports a sensible,
        // pre-actuation mark.
        private var eventTime = SystemClock.uptimeMillis()
        // Window id → its newest TYPE_VIEW_TEXT_CHANGED, which `/keys` confirms an entry by (BE-0548).
        // Keyed by window like [evictions], so another window's field cannot confirm this entry.
        private val textChanges = LinkedHashMap<Int, Long>()
        // Window id → "<package>=<time>" of its newest evicting event. Keyed by window so an eviction
        // in an unrelated window (the status-bar clock every dump carries) cannot pass for one in the
        // window under test; re-inserted on update so the eldest entry is the one bounded out.
        private val evictions = LinkedHashMap<Int, String>()
        private val events = ArrayDeque<String>()

        /**
         * Record every delivered event, with no filtering by type or package: classification happens
         * here, on the record, so no delivered event goes unrecorded. Wakes any reader waiting for a
         * postdating event.
         */
        fun record(event: AccessibilityEvent) = lock.withLock {
            val time = event.eventTime
            val pkg = event.packageName?.toString() ?: "-"
            eventTime = time
            if (event.eventType == AccessibilityEvent.TYPE_VIEW_TEXT_CHANGED) {
                textChanges.remove(event.windowId)
                textChanges[event.windowId] = time
                if (textChanges.size > EVICTION_WINDOWS_MAX) textChanges.remove(textChanges.keys.first())
            }
            if (event.eventType !in NON_EVICTING_EVENT_TYPES) {
                evictions.remove(event.windowId)
                evictions[event.windowId] = "$pkg=$time"
                if (evictions.size > EVICTION_WINDOWS_MAX) evictions.remove(evictions.keys.first())
            }
            events.addLast("$time:${AccessibilityEvent.eventTypeToString(event.eventType)}:${event.windowId}:$pkg")
            if (events.size > EVENT_LOG_MAX) events.removeFirst()
            advanced.signalAll()
        }

        /** [EVICT_MARK_HEADER]'s value: `<windowId>:<package>=<time>` per window, `;`-joined. */
        fun evictionsHeader(): String = lock.withLock {
            evictions.entries.joinToString(";") { (window, mark) -> "$window:$mark" }
        }

        /** [EVENT_LOG_HEADER]'s value: `<time>:<type>:<windowId>:<package>`, oldest first. */
        fun eventLogHeader(): String = lock.withLock { events.joinToString(";") }

        /** The newest text change's device-clock time in one window, or 0 before the first. */
        fun lastTextChange(windowId: Int): Long = lock.withLock { textChanges[windowId] ?: 0L }

        /** The most recent event's device-clock time, as of now. */
        fun current(): Long = lock.withLock { eventTime }

        /**
         * Block until an event postdates [since], or [budgetMs] elapses. A genuine condition wait: it
         * returns the instant an event arrives past the mark, and the budget only caps a lag that
         * never comes — never a fixed delay. [since] is a Double because the host carries the mark as
         * one; device event times are whole milliseconds, so the comparison stays exact.
         */
        fun awaitPostdate(since: Double, budgetMs: Long) = lock.withLock {
            var remaining = TimeUnit.MILLISECONDS.toNanos(budgetMs)
            while (eventTime.toDouble() <= since && remaining > 0L) {
                remaining = advanced.awaitNanos(remaining)
            }
        }
    }

    private companion object {
        const val TAG = "BajutsuResidentServer"
        const val PORT = 6790

        // The number GET /health states (BE-0563). The host requires an exact match with its own
        // `ANDROID_RUNNER_PROTOCOL` (`bajutsu/common/devices/runner_protocol.py`), so raise both
        // together when the two sides stop being compatible.
        const val RUNNER_PROTOCOL = 2
        const val BACKLOG = 16
        const val SO_TIMEOUT_MS = 5_000

        // The response header GET /source stamps with the read mark (BE-0332 Unit 3): the device-clock
        // time of the newest accessibility event observed as of the served dump. Kept in sync with the
        // host side (`bajutsu/common/backend_cli/adb_resident.py` `_READ_MARK_HEADER`).
        const val READ_MARK_HEADER = "X-Bajutsu-Read-Mark"

        // The response header GET /source stamps with each opted-in view's own `View.getZ()`
        // (BE-0355 Unit 3). Carried in a header for the same reason the read mark is: the XML body
        // stays byte-identical to `uiautomator dump`'s, so `parse_hierarchy` is unchanged. Kept in
        // sync with the host side (`bajutsu/common/backend_cli/adb_resident.py` `_NATIVE_Z_HEADER`).
        const val NATIVE_Z_HEADER = "X-Bajutsu-Native-Z"

        // The response header POST /act stamps when an accessibility event postdated the injection it
        // just made (BE-0339 Unit 5): the device-clock time of that event. Its *absence* is the answer
        // when none came, which is also what an older server returns — see `publishHeader`. Kept in
        // sync with the host side (`bajutsu/common/backend_cli/adb_resident.py` `_ACT_PUBLISH_HEADER`).
        const val ACT_PUBLISH_HEADER = "X-Bajutsu-Act-Publish"

        // The response header GET /source and a confirmed POST /act stamp on their tree: `true` when
        // two consecutive dumps agreed, `false` when [settled] gave up (BE-0505). An older server
        // sends none. Kept in sync with the host side (`adb_resident` `_SETTLED_HEADER`).
        const val SETTLED_HEADER = "X-Bajutsu-Settled"

        // Beside a `false` [SETTLED_HEADER]: the `l,t,r,b` rectangles, joined by `;`, of every node
        // the last pair of dumps moved (BE-0573). Absent whenever that list could be incomplete, which
        // the host reads as the whole tree unsettled — the same as an older server. Kept in sync with
        // the host side (`adb_resident` `_UNSETTLED_FRAMES_HEADER`).
        const val UNSETTLED_FRAMES_HEADER = "X-Bajutsu-Unsettled-Frames"

        // The shape and capture time of a `/render-grid` reply, whose body is the cells alone.
        const val GRID_COLUMNS_HEADER = "X-Bajutsu-Grid-Columns"
        const val GRID_ROWS_HEADER = "X-Bajutsu-Grid-Rows"
        const val GRID_CAPTURED_AT_HEADER = "X-Bajutsu-Grid-Captured-At"

        // How long a `/render-grid` waits for a capture to become available, and how often it asks.
        const val CAPTURE_BUDGET_MS = 1_500L
        const val CAPTURE_POLL_MS = 50L

        // The response headers GET /source?events=1 stamps with [ReadMark]'s event records (BE-0490 Unit 3):
        // the newest cache-evicting event per window, and the bounded log of recent event types. Read
        // by the on-device verification (`tests/test_cache_drop_ondevice_android.py`), not by the
        // driver, which neither needs nor parses them.
        const val EVICT_MARK_HEADER = "X-Bajutsu-Evict-Mark"
        const val EVENT_LOG_HEADER = "X-Bajutsu-Event-Log"

        // Bounds on those records, so a header stays a header: a handful of windows are ever on screen,
        // and a fixture's change publishes a few events, not dozens.
        const val EVICTION_WINDOWS_MAX = 16
        const val EVENT_LOG_MAX = 64

        // The event types the platform cache (`AccessibilityCache.onAccessibilityEvent`, API 34) evicts
        // no node for at all. Classification is conservative by listing the exceptions rather than the
        // evictions: an unlisted, future, or misjudged type counts as evicting, so a mistake here fails
        // a verification fixture as invalid and never certifies a stale read. A click is *not* here:
        // the platform refreshes a click's source node, as it does a text or selection change's.
        val NON_EVICTING_EVENT_TYPES = setOf(
            AccessibilityEvent.TYPE_VIEW_LONG_CLICKED,
            AccessibilityEvent.TYPE_VIEW_CONTEXT_CLICKED,
            AccessibilityEvent.TYPE_VIEW_HOVER_ENTER,
            AccessibilityEvent.TYPE_VIEW_HOVER_EXIT,
            AccessibilityEvent.TYPE_TOUCH_INTERACTION_START,
            AccessibilityEvent.TYPE_TOUCH_INTERACTION_END,
            AccessibilityEvent.TYPE_TOUCH_EXPLORATION_GESTURE_START,
            AccessibilityEvent.TYPE_TOUCH_EXPLORATION_GESTURE_END,
            AccessibilityEvent.TYPE_GESTURE_DETECTION_START,
            AccessibilityEvent.TYPE_GESTURE_DETECTION_END,
            AccessibilityEvent.TYPE_ANNOUNCEMENT,
            AccessibilityEvent.TYPE_NOTIFICATION_STATE_CHANGED,
        )

        // How long POST /act waits for its own gesture to publish before answering unconfirmed.
        //
        // Not a correctness bound — but not free either, and the difference is what sizes it. The
        // whole window is spent before the reply goes out, so a gesture that publishes nothing pays it
        // *and then* still arms the read-lag barrier the host armed for every gesture before this
        // change. The window therefore trades a fixed cost on the gestures that confirm nothing
        // against a barrier saved on the ones that do; what it never decides is whether skipping that
        // barrier is safe.
        //
        // An eighth of the host's own budget (`AdbDriver._READ_LAG_S`, 4 s), because the two waits are
        // not interchangeable: this one is paid inline on every gesture, while the host's is spent
        // lazily and is often absorbed by reads the scenario was taking anyway. Widening it to catch
        // more publishes is therefore not free — it lengthens every gesture that confirms none, and a
        // gesture that moves no frame is routine (`AdbDriver._await_catchup` says so at its timeout).
        const val ACT_PUBLISH_BUDGET_MS = 500L

        // The extra-data key an opted-in view advertises. This server is app-independent by design
        // (see settings.gradle.kts), so it names the key rather than depending on the app-side
        // library that answers it — kept in sync with `BajutsuAndroid`'s `BajutsuZOrder` and with
        // `bajutsu/common/drivers/adb.py`.
        const val NATIVE_Z_KEY = "dev.bajutsu.EXTRA_DATA_NATIVE_Z"

        // Past this the reading is dropped rather than truncated (see `nativeZHeader`).
        const val NATIVE_Z_HEADER_MAX = 8_000

        // How long GET /source?since= waits for an event to postdate the requested mark before dumping
        // the latest tree anyway (BE-0332 Unit 4). A ceiling on the read lag, not a fixed delay: the
        // wait releases the instant an event arrives past the mark. Kept well inside the host's
        // `fetch_source` 5 s HTTP timeout, and shorter than the host's own read-lag budget
        // (`AdbDriver._READ_LAG_S`, 4 s) so the host re-poll stays the outer bound. The read-lag
        // investigation saw the post-gesture update land within ~2 s (BE-0332 Motivation).
        const val POSTDATE_BUDGET_MS = 2_000L

        // What one request may wait when the host names no budget. `adb_resident/budgets.py` is where
        // these numbers are chosen and why they fit the host's timeouts, and a host test holds this
        // file to it (`tests/test_adb_resident_budgets.py`).
        const val DEFAULT_WAIT_BUDGET_MS = 3_500L

        // The most any one idle wait may take. A screen that is not idle after a second will not be
        // idle after ten for this request's purposes; the budget is better left for the mark.
        const val IDLE_WAIT_MS = 1_000L

        // Classes the platform dumper never flags as lacking an accessibility label (BE-0537).
        val NAF_EXCLUDED_CLASSES = listOf(
            "android.widget.GridView",
            "android.widget.GridLayout",
            "android.widget.ListView",
            "android.widget.TableLayout",
        )

        // `dumpWindowHierarchy` waits for idle this many times inside itself (measured: see
        // [WaitBudget]), so a dump's share of what is left is divided by it.
        const val WAITS_PER_DUMP = 2L

        // What the tree a confirmed gesture carries back may wait, spent after the gesture landed.
        const val ACT_TREE_BUDGET_MS = 1_500L

        // Max reads per `settled` call — shared by `settledDump` (whole hierarchy) and `settledActBounds`
        // (one element's bounds) — the tearing barrier layered under the mark gate (BE-0332 Unit 4). A
        // settled read matches on the 2nd attempt; the headroom absorbs a republish that lands mid-read
        // without letting an animated value spin forever. Same value the retired `stableHierarchy` used,
        // now scoped to tearing while the mark decides staleness.
        const val SETTLE_DUMPS = 4

        /**
         * Prefetch flags for the traversal's child and root fetches (BE-0537, API 33+): up to 50 nodes of
         * the subtree per binder call, and the next fetch may not cancel a prefetch in flight.
         */
        val PREFETCH_FLAGS =
            AccessibilityNodeInfo.FLAG_PREFETCH_DESCENDANTS_DEPTH_FIRST or
                AccessibilityNodeInfo.FLAG_PREFETCH_UNINTERRUPTIBLE

        // Read so a body can be taken off a reused connection; see `readRequest`.
        const val CONTENT_LENGTH_HEADER = "content-length:"
        const val AUTHORIZATION_HEADER = "authorization:"

        // Far above any text a scenario types, which is the only body a request carries.
        const val MAX_BODY_BYTES = 1 shl 20
        const val DRAIN_CHUNK = 4096

        const val TEXT = "text/plain; charset=utf-8"
        const val BAD_REQUEST = "400 Bad Request"

        // A resolved-but-changed target: the identity the host sent no longer names the same number of
        // nodes here, so the screen moved between its resolve and this call. 409 rather than 404 —
        // nothing is missing, the state simply conflicts — and the host answers by re-resolving, as the
        // XCUITest channel does for its own stale handles (BE-0289).
        const val STALE_STATUS = "409 Conflict"

        // The platform rejected the injection outright (`UiDevice.click` / `.swipe` /
        // `UiAutomation.injectInputEvent` returned false) — the gesture never reached the screen, so it
        // is safe to answer loudly rather than claim `200 OK` on a touch that did not land. The host's
        // `adb_resident.act` treats any non-{200,404,409} status as `AdbResidentError`, which degrades
        // this one gesture to the coordinate path without latching the channel — exactly right here,
        // since nothing was injected and a coordinate retry is not a second touch.
        const val INJECT_FAILED_STATUS = "500 Internal Server Error"

        // `/keys` found input focus on a node that is not editable and injected nothing; the host types
        // that entry with `input text` instead.
        const val NOT_EDITABLE_STATUS = "412 Precondition Failed"

        // The device understood a `/type` request and will not perform it on this field. Any non-200
        // fails the step on the host, so the distinct status only keeps the wire honest.
        const val UNPROCESSABLE_STATUS = "422 Unprocessable Entity"

        // POST /gesture's contact fields: each finger's start then end, first finger then second.
        val GESTURE_FIELDS = listOf("x0s", "y0s", "x0e", "y0e", "x1s", "y1s", "x1e", "y1e")

        // What `/keys` waits for idle after its last key, before reading the text-change event.
        const val KEYS_IDLE_BUDGET_MS = 1_000L

        // How long `/type` and `/keys` wait for input focus to arrive after the tap that asked for it.
        const val FOCUS_BUDGET_MS = 2_000L
        const val FOCUS_POLL_MS = 20L

        // How long `/keys` waits for the input method's window before typing without it.
        const val IME_WINDOW_BUDGET_MS = 500L

        // How many nodes the cache-free focus walk reads before giving up; an app screen holds far
        // fewer, so the bound only stops a pathological tree from eating the focus budget.
        const val FOCUS_WALK_LIMIT = 2_000

        // The element identity the host addresses a gesture by, as (query parameter, XML attribute).
        // Four fields, none of them a coordinate: the host picks the element, and this names it again
        // against a dump taken here.
        val IDENTITY_FIELDS = listOf(
            "rid" to "resource-id",
            "desc" to "content-desc",
            "text" to "text",
            "cls" to "class",
        )

        // SystemUI owns the status/navigation-bar windows that dumpWindowHierarchy's full tree carries
        // and the platform `uiautomator dump` (active window only) omits. The host drops these before
        // it counts matches (`bajutsu/common/backend_cli/adb_resident.py` narrowed_root, keyed off this same
        // package name) — matchingBounds below must drop them too, or a count taken over the full dump
        // disagrees with one taken over the host's narrowed copy.
        val SYSTEM_DECOR_PACKAGES = setOf("com.android.systemui")

        // The two SystemUI nodes the host reads a heads-up notification from, kept in step with
        // `bajutsu/common/drivers/adb/_functions.py` (`_HEADS_UP_STATUS_BAR`, `_NOTIFICATION_ROW`).
        val HEADS_UP_IDS = setOf(
            "com.android.systemui:id/heads_up_status_bar_view",
            "com.android.systemui:id/expandableNotificationRow",
        )

        // What says which node this is: the settle verdict compares these, its depth, its content
        // description, and its bounds alone (BE-0505). A change here changes the tree's shape, so an
        // unsettled verdict then names no moved rectangles (BE-0573).
        val IDENTITY_ATTRIBUTES = listOf("package", "class", "resource-id")

        // The wheel `/setPickerValue` drives, and the child that shows its selected row (BE-0480).
        // Kept in step with the host's `_NUMBER_PICKER_CLASS` (`bajutsu/common/drivers/adb/_functions.py`).
        const val NUMBER_PICKER_CLASS = "android.widget.NumberPicker"
        const val NUMBER_PICKER_INPUT_ID = "android:id/numberpicker_input"

        // The reason tokens a `/setPickerValue` refusal leads its body with; the host maps each to its
        // own error (`adb_resident.set_picker_value`).
        const val NOT_A_PICKER_WHEEL = "not-a-picker-wheel"
        const val PICKER_VALUE_ABSENT = "picker-value-absent"
        const val PICKER_WALK_EXHAUSTED = "picker-walk-exhausted"
        const val PICKER_IMMOVABLE = "picker-immovable"
        const val PICKER_WHEEL_AMBIGUOUS = "picker-wheel-ambiguous"

        // The most rows one `/setPickerValue` steps across both passes. A spinner `DatePicker`'s year
        // wheel spans about 200 rows, so a walk to its far edge and back still fits.
        const val MAX_PICKER_ROWS = 400

        // How long one row's wait gives the wheel to show its next row. `NumberPicker` animates each
        // step for 300ms, and an API 34 arm64 emulator took 142ms to 1469ms per row (median 625ms,
        // 38 rows, read from the `picker row` log line), so the budget sits just above that maximum.
        // A row that outlasts it twice in a row ends the walk as `picker-walk-exhausted`; it never
        // reads as an edge. With the row cap it sets the walk deadline, which `adb_resident/budgets.py`
        // sizes the host timeout by (`tests/test_adb_resident_budgets.py` holds the two ends together).
        const val PICKER_ROW_BUDGET_MS = 1_500L

        // How often a row's wait re-reads the wheel: a poll cadence, not a delay.
        const val PICKER_POLL_MS = 20L

        // How long a landed row must hold before the walk reports it. Longer than `NumberPicker`'s
        // 300ms one-row animation, so a step still in flight shows before the reply goes out.
        const val PICKER_LANDING_HOLD_MS = 400L

        // `UiDevice.swipe` paces a drag in steps of about this long, so a press-and-hold's duration is
        // requested as a step count.
        const val SWIPE_STEP_MS = 10
        const val DEFAULT_LONG_PRESS_MS = 700

        // The double tap's two intervals, both comfortably inside the platform's 300ms window and
        // above Compose's 40ms floor (`doubleTapMinTimeMillis`, which rejects a pair that arrives too
        // fast to be two deliberate taps). Chosen numbers, not measured ones — that is the point.
        const val TAP_HOLD_MS = 40L
        const val INTER_TAP_MS = 60L
    }
}

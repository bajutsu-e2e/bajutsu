package dev.bajutsu.android.server

import android.util.Log
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import androidx.test.uiautomator.UiDevice
import org.junit.Test
import org.junit.runner.RunWith
import java.net.InetAddress
import java.net.ServerSocket

private const val PORT = 6790
private const val BACKLOG = 16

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
    @Test
    fun serve() {
        // The secret this launch shares with the host that started it. Refuse to serve at all rather
        // than serve unauthenticated: without a secret there is nothing to tell the host from any
        // other app on the device.
        val token = InstrumentationRegistry.getArguments().getString(ChannelAuth.TOKEN_ARGUMENT).orEmpty()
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
        val requests = RequestLoop(token, Session(device, readMark))
        // The IPv4 loopback by address, not `getLoopbackAddress()`, which answers `::1` on a device
        // that prefers IPv6. `adb forward` tries IPv4 first, so a server on `::1` would leave
        // 127.0.0.1 free for another process to listen on and be reached ahead of this one.
        val loopback = InetAddress.getByAddress(byteArrayOf(127, 0, 0, 1))
        ServerSocket(PORT, BACKLOG, loopback).use { server ->
            Log.i(TAG, "resident UI Automator server listening on 127.0.0.1:$PORT")
            // One connection at a time, one request at a time: the server is serial by construction.
            while (true) {
                serveOneConnection(server, requests)
            }
        }
    }

    // Keep the loop — and so the warm session — alive across a bad connection: a
    // broken pipe or abrupt disconnect on one request must not kill the resident
    // @Test, or every read would pay `uiautomator dump`'s startup cost again.
    private fun serveOneConnection(
        server: ServerSocket,
        requests: RequestLoop,
    ) {
        try {
            server.accept().use(requests::serve)
        } catch (e: Exception) {
            Log.w(TAG, "dropped one connection", e)
        }
    }
}

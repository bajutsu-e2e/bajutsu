package dev.bajutsu.android.server

import android.app.UiAutomation
import android.graphics.Point
import android.graphics.Rect
import android.os.SystemClock
import android.view.InputDevice
import android.view.MotionEvent
import androidx.test.uiautomator.UiDevice

private const val DEFAULT_LONG_PRESS_MS = 700

// The double tap's two intervals, both comfortably inside the platform's 300ms window and
// above Compose's 40ms floor (`doubleTapMinTimeMillis`, which rejects a pair that arrives too
// fast to be two deliberate taps). Chosen numbers, not measured ones — that is the point.
private const val TAP_HOLD_MS = 40L
private const val INTER_TAP_MS = 60L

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
 * tree includes, because `count` is a count: [matchingBounds] drops SystemUI's own windows
 * the same way the host's `narrowed_root` does, so a node whose bare identity happens to
 * collide with an equally bare SystemUI container is not counted here when the host never counted
 * it either.
 *
 * The win is the gap. Resolving here puts the read and the injection microseconds apart in one
 * process, where the host path spends a round trip plus `adb shell input`'s JVM startup between
 * them — the window in which a still-settling screen moves out from under a computed coordinate.
 * The tree this resolves against is made current the same way [answerSource]'s is: a `since` mark
 * is honored first, so the bounds read here postdate the gesture the host is following up on. And
 * the gesture this injects is followed to its own publish before the answer goes out — see
 * [landedAnswer], which is what lets the host skip the read-lag barrier for it (BE-0339 Unit 5).
 */
internal fun answerAct(
    session: Session,
    request: Request,
): Answer {
    // Validated first, and never defaulted. A missing or malformed field here would otherwise
    // pick an element by assumption — `index` 0 of `count` 1 — which is exactly the guess this
    // endpoint exists to refuse. An identity field may legitimately be empty (a node with no
    // text), so presence is required and emptiness is not. Before the waits below, so a request
    // that cannot be served does not first spend the postdate budget earning its `400`.
    val kind = request.param("kind") ?: refuse(BAD_REQUEST, "no kind\n")
    val wanted = wantedElement(request)
    val budget = WaitBudget("act", session.device, request.budgetMs(), request.idleCapMs())
    session.awaitCurrentScreen(request, budget)
    val matches = settledActBounds(session.device, wanted.identity, budget, request.readsByTraversal())
    budget.report()
    val bounds = wanted.boundsIn(matches)
    // Each injector's boolean return is the only signal that the touch actually reached the
    // screen — `UiDevice.click` and `UiAutomation.injectInputEvent` (via [injectLongPress] and
    // [injectDoubleTap]) both report `false` when the platform rejects the event. Answering
    // `200 OK` regardless would hand the host a *confirmed* landing: the publish header and the
    // tree below would be trusted for a gesture that may have stopped partway. A non-200 (see
    // [INJECT_FAILED_STATUS]) instead tells the host the gesture was refused, so it fails the
    // step rather than pass it or inject a second touch.
    val injectedAt = SystemClock.uptimeMillis()
    if (!injectTouch(session.device, request, kind, bounds)) {
        refuse(INJECT_FAILED_STATUS, "$kind rejected by the platform\n")
    }
    return landedAnswer(session, request, injectedAt, request.idleCapMs())
}

// Inject the gesture `kind` names at the middle of `bounds`; whether the platform accepted it.
private fun injectTouch(
    device: UiDevice,
    request: Request,
    kind: String,
    bounds: Rect,
): Boolean {
    val x = bounds.centerX()
    val y = bounds.centerY()
    return when (kind) {
        "tap" -> {
            device.click(x, y)
        }

        "longPress" -> {
            val ms = request.param("durationMs")?.toIntOrNull() ?: DEFAULT_LONG_PRESS_MS
            injectLongPress(x, y, ms.toLong())
        }

        "doubleTap" -> {
            injectDoubleTap(Point(x, y))
        }

        else -> {
            refuse(BAD_REQUEST, "unknown kind $kind\n")
        }
    }
}

// A contact held at `x`,`y` for `durationMs`, as long as the host's `input swipe x y x y <ms>`.
private fun injectLongPress(
    x: Int,
    y: Int,
    durationMs: Long,
): Boolean {
    val automation = uiAutomation()
    return PressAndHold.inject(durationMs, SystemClock::uptimeMillis, SystemClock::sleep) { phase, down, at ->
        val action =
            when (phase) {
                PressAndHold.Phase.DOWN -> MotionEvent.ACTION_DOWN
                PressAndHold.Phase.UP -> MotionEvent.ACTION_UP
                PressAndHold.Phase.CANCEL -> MotionEvent.ACTION_CANCEL
            }
        inject(automation, action, down, at, Point(x, y))
    }
}

// Two taps whose separation is *stated*, not hoped for — the whole reason this gesture is here.
//
// Every earlier recipe left the inter-tap gap to something incidental and bet it would land inside
// the platform's double-tap window: `input tap ; input tap` paid a JVM startup between the taps
// (BE-0210), the rooted `sendevent` sequence pays five process spawns (BE-0208), and two
// [UiDevice.click] calls pay `click`'s internal settle. All three pass on a fast host and fail on a
// loaded one, which is the shape of a flake rather than a bug — the CI emulator failed with the
// touches visibly landing and the app treating them as two single taps.
//
// Building the events here fixes that: [MotionEvent.getEventTime] is what the platform's detector
// measures, and these timestamps are chosen rather than observed. The sleep is not a wait for a
// condition — nothing is being polled — it is the gesture's own duration, the same way a long
// press holds for the duration it was asked for; it keeps the real interval and the stamped one
// honest for a detector that consults either.
//
// Returns true only when both contacts were accepted by the platform; see [answerAct]'s injection
// check.
private fun injectDoubleTap(at: Point): Boolean {
    val automation = uiAutomation()
    val first = SystemClock.uptimeMillis()
    val firstOk = injectTap(automation, first, at)
    SystemClock.sleep(TAP_HOLD_MS + INTER_TAP_MS)
    val secondOk = injectTap(automation, first + TAP_HOLD_MS + INTER_TAP_MS, at)
    return firstOk && secondOk
}

// One down/up contact at `at`, stamped from `downTime` and held for [TAP_HOLD_MS].
private fun injectTap(
    automation: UiAutomation,
    downTime: Long,
    at: Point,
): Boolean {
    val down = inject(automation, MotionEvent.ACTION_DOWN, downTime, downTime, at)
    val up = inject(automation, MotionEvent.ACTION_UP, downTime, downTime + TAP_HOLD_MS, at)
    return down && up
}

private fun inject(
    automation: UiAutomation,
    action: Int,
    downTime: Long,
    eventTime: Long,
    at: Point,
): Boolean {
    val event = MotionEvent.obtain(downTime, eventTime, action, at.x.toFloat(), at.y.toFloat(), 0)
    event.source = InputDevice.SOURCE_TOUCHSCREEN
    return try {
        // Synchronous: the call returns once the event has been dispatched, so the second contact
        // cannot overtake the first and invert the pair the detector is trying to read.
        automation.injectInputEvent(event, true)
    } finally {
        event.recycle()
    }
}

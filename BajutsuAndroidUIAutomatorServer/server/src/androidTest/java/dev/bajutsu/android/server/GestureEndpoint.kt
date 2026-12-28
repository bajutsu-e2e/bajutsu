package dev.bajutsu.android.server

import android.os.SystemClock
import android.view.InputDevice
import android.view.MotionEvent

// POST /gesture's contact fields: each finger's start then end, first finger then second.
private val GESTURE_FIELDS = listOf("x0s", "y0s", "x0e", "y0e", "x1s", "y1s", "x1e", "y1e")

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
 * event, and [INJECT_FAILED_STATUS] otherwise — the same contract as [answerAct].
 */
internal fun answerGesture(request: Request): Answer {
    val coords = GESTURE_FIELDS.map(request::requiredInt)
    val durationMs =
        request.param("durationMs")?.toLongOrNull()?.takeIf { it > 0 }
            ?: refuse(BAD_REQUEST, "no usable durationMs\n")
    val steps =
        request.param("steps")?.toIntOrNull()?.takeIf { it > 0 }
            ?: refuse(BAD_REQUEST, "no usable steps\n")
    // x0s y0s x0e y0e x1s y1s x1e y1e, in the order GESTURE_FIELDS names them.
    val first = Contact(coords[0], coords[1], coords[2], coords[3])
    val second = Contact(coords[4], coords[5], coords[6], coords[7])
    if (!TwoFingerGesture(first, second, durationMs / steps).inject(steps)) {
        refuse(INJECT_FAILED_STATUS, "gesture rejected by the platform\n")
    }
    return textAnswer(OK_STATUS, "ok\n")
}

// The second pointer's index, as a multi-pointer action carries it.
private const val SECOND_POINTER = 1 shl MotionEvent.ACTION_POINTER_INDEX_SHIFT

// One finger's straight path, from (`xs`, `ys`) to (`xe`, `ye`).
private class Contact(
    val xs: Int,
    val ys: Int,
    val xe: Int,
    val ye: Int,
) {
    fun pointAt(t: Float): Pair<Float, Float> = Pair(xs + (xe - xs) * t, ys + (ye - ys) * t)
}

// Both fingers down, `steps` interleaved moves along their paths, both fingers up.
//
// The shape the rooted `sendevent` sweep writes as raw slots, built here as `MotionEvent`s the
// platform's gesture detectors read: `ACTION_DOWN` for the first pointer, `ACTION_POINTER_DOWN`
// for the second, `ACTION_MOVE` carrying both, then `ACTION_POINTER_UP` and `ACTION_UP`. Event
// times are stated rather than observed, as `/act`'s double tap's are, and the sleep between moves
// is the gesture's own duration, not a wait on any condition. Stops at the first rejected event
// and lifts whatever is down, so a refused gesture never leaves a finger on the screen.
private class TwoFingerGesture(
    private val first: Contact,
    private val second: Contact,
    private val stepMs: Long,
) {
    private val automation = uiAutomation()
    private val down = SystemClock.uptimeMillis()
    private var now = down

    // Whether the platform accepted every event.
    fun inject(steps: Int): Boolean =
        send(MotionEvent.ACTION_DOWN, 1, 0f) &&
            // Only the first pointer is down until this one lands, so a refusal cancels that one alone.
            sendBoth(MotionEvent.ACTION_POINTER_DOWN or SECOND_POINTER, 0f, pointersDown = 1) &&
            (1..steps).all { step ->
                SystemClock.sleep(stepMs)
                now += stepMs
                sendBoth(MotionEvent.ACTION_MOVE, step.toFloat() / steps)
            } &&
            // Both pointers are still down when this is refused, so a one-pointer ACTION_UP would be
            // an inconsistent stream the dispatcher drops; both are cancelled instead.
            sendBoth(MotionEvent.ACTION_POINTER_UP or SECOND_POINTER, 1f) &&
            send(MotionEvent.ACTION_UP, 1, 1f)

    // Send an event carrying both pointers, cancelling the ones already down when it is refused.
    private fun sendBoth(
        action: Int,
        t: Float,
        pointersDown: Int = 2,
    ): Boolean {
        val accepted = send(action, 2, t)
        if (!accepted) send(MotionEvent.ACTION_CANCEL, pointersDown, t)
        return accepted
    }

    private fun send(
        action: Int,
        pointers: Int,
        t: Float,
    ): Boolean = injectPointers(action, listOf(first.pointAt(t), second.pointAt(t)).take(pointers))

    // One multi-pointer touchscreen event; pointer ids are the list's indices.
    private fun injectPointers(
        action: Int,
        points: List<Pair<Float, Float>>,
    ): Boolean {
        val properties =
            Array(points.size) { i ->
                MotionEvent.PointerProperties().apply {
                    id = i
                    toolType = MotionEvent.TOOL_TYPE_FINGER
                }
            }
        val coords =
            Array(points.size) { i ->
                MotionEvent.PointerCoords().apply {
                    x = points[i].first
                    y = points[i].second
                    pressure = 1f
                    size = 1f
                }
            }
        val event =
            MotionEvent.obtain(
                down,
                now,
                action,
                points.size,
                properties,
                coords,
                0,
                0,
                1f,
                1f,
                0,
                0,
                InputDevice.SOURCE_TOUCHSCREEN,
                0,
            )
        return try {
            // Synchronous for the reason `/act`'s taps are: a move must not overtake the down it follows.
            automation.injectInputEvent(event, true)
        } finally {
            event.recycle()
        }
    }
}

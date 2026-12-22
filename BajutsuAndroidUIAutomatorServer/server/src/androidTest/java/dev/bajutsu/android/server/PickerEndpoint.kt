package dev.bajutsu.android.server

import android.graphics.Rect
import android.os.SystemClock
import android.util.Log
import android.view.accessibility.AccessibilityNodeInfo

// The reason tokens a `/setPickerValue` refusal leads its body with; the host maps each to its
// own error (`adb_resident.set_picker_value`).
private const val NOT_A_PICKER_WHEEL = "not-a-picker-wheel"
private const val PICKER_VALUE_ABSENT = "picker-value-absent"
private const val PICKER_WALK_EXHAUSTED = "picker-walk-exhausted"
private const val PICKER_IMMOVABLE = "picker-immovable"
private const val PICKER_WHEEL_AMBIGUOUS = "picker-wheel-ambiguous"

/**
 * Move the `NumberPicker` wheel the host resolved to the row showing `value` (BE-0480).
 *
 * The opening is [answerAct]'s, so the wheel is addressed exactly as a tap target is: identity,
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
internal fun answerSetPickerValue(
    session: Session,
    request: Request,
): Answer {
    val wanted = wantedElement(request)
    // Present but possibly empty, like an identity field: an empty row label is still a label.
    val value = request.param("value") ?: refuse(BAD_REQUEST, "no value\n")
    val budget = WaitBudget("setPickerValue", session.device, request.budgetMs(), IDLE_WAIT_MS)
    session.awaitCurrentScreen(request, budget)
    // The wheel lookup keeps the dump: its idle waits guard the picker rows (BE-0537 Not doing).
    // Only the tree the landed reply carries follows `read=traverse`.
    val matches = settledActBounds(session.device, wanted.identity, budget, traverse = false)
    budget.report()
    val bounds = wanted.boundsIn(matches)
    // A throw mid-walk would otherwise drop the connection, which the host can only read as a
    // lost reply ("may have moved"); answering it names the cause instead.
    return try {
        walkAnswer(session, request, wanted.identity, bounds, value)
    } catch (e: RuntimeException) {
        Log.w(TAG, "setPickerValue walk threw", e)
        textAnswer(INJECT_FAILED_STATUS, "the walk threw ${e.javaClass.simpleName}\n")
    }
}

private fun walkAnswer(
    session: Session,
    request: Request,
    want: List<String>,
    bounds: Rect,
    value: String,
): Answer {
    val wheel = wheelAt(bounds, want)
    val start =
        wheelValue(wheel) ?: refusePicker(NOT_A_PICKER_WHEEL, "the wheel at $bounds shows no input row")
    // Taken before the first step, for the reason [landedAnswer]'s publish check gives for `injectedAt`.
    val injectedAt = SystemClock.uptimeMillis()
    val walk = WheelWalk(wheel, start, value)
    val end = walk.run()
    val rows = walk.rows
    return when (end) {
        WalkEnd.LANDED -> {
            landedAnswer(session, request, injectedAt, IDLE_WAIT_MS)
        }

        WalkEnd.ABSENT -> {
            refusePicker(PICKER_VALUE_ABSENT, "the wheel holds no row \"$value\" ($rows rows walked)")
        }

        WalkEnd.IMMOVABLE -> {
            refusePicker(PICKER_IMMOVABLE, "the wheel at $bounds refused both scroll directions")
        }

        WalkEnd.STALLED -> {
            refusePicker(PICKER_WALK_EXHAUSTED, "row $rows did not change within ${2 * PICKER_ROW_BUDGET_MS}ms")
        }

        WalkEnd.ROW_CAP -> {
            refusePicker(PICKER_WALK_EXHAUSTED, "hit the $MAX_PICKER_ROWS-row cap before the row")
        }

        WalkEnd.DEADLINE -> {
            refusePicker(PICKER_WALK_EXHAUSTED, "hit the ${WALK_DEADLINE_MS}ms deadline after $rows rows")
        }

        WalkEnd.UNSETTLED -> {
            refuse(INJECT_FAILED_STATUS, "the wheel left the row after reaching it\n")
        }

        WalkEnd.LOST -> {
            refuse(INJECT_FAILED_STATUS, "the wheel left the screen mid-walk\n")
        }
    }
}

private fun wheelAt(
    bounds: Rect,
    want: List<String>,
): AccessibilityNodeInfo =
    when (val found = pickerWheelAt(bounds, want)) {
        is WheelSearch.Found -> {
            found.node
        }

        WheelSearch.Absent -> {
            refusePicker(NOT_A_PICKER_WHEEL, "no android.widget.NumberPicker at $bounds")
        }

        is WheelSearch.Ambiguous -> {
            refusePicker(PICKER_WHEEL_AMBIGUOUS, "${found.count} nodes match the wheel's identity at $bounds")
        }

        WheelSearch.TooLarge -> {
            refuse(
                INJECT_FAILED_STATUS,
                "the node search stopped at $NODE_WALK_LIMIT nodes before $bounds\n",
            )
        }
    }

private fun refusePicker(
    reason: String,
    detail: String,
): Nothing = refuse(UNPROCESSABLE_STATUS, "$reason: $detail\n")

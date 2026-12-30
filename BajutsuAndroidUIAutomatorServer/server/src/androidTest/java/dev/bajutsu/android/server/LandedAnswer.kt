package dev.bajutsu.android.server

import android.util.Log

// The response header POST /act stamps when an accessibility event postdated the injection it
// just made (BE-0339 Unit 5): the device-clock time of that event. Its *absence* is the answer
// when none came, which is also what an older server returns — see `publishHeader`. Kept in
// sync with the host side (`bajutsu/common/backend_cli/adb_resident/_functions.py` `_ACT_PUBLISH_HEADER`).
internal const val ACT_PUBLISH_HEADER = "X-Bajutsu-Act-Publish"

internal const val HIERARCHY_CONTENT_TYPE = "application/xml; charset=utf-8"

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
internal const val ACT_PUBLISH_BUDGET_MS = 500L

// What the tree a confirmed gesture carries back may wait, spent after the gesture landed.
private const val ACT_TREE_BUDGET_MS = 1_500L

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
 *
 * A dump that fails also gets the bare `ok`, with the publish header: the gesture has landed, and
 * the host only loses the read it would have saved.
 */
internal fun landedAnswer(
    session: Session,
    request: Request,
    injectedAt: Long,
    idleCapMs: Long,
): Answer {
    val wantTree = request.param("tree") != "0"
    val traverse = request.readsByTraversal()
    val published = publishHeader(session.readMark, injectedAt)
    if (published.isEmpty() || !wantTree) return textAnswer(OK_STATUS, "ok\n")
    // Snapshot before the settle, for the reason [answerSource] states at length: the mark must
    // never outrun the body it is stamped on, or a stale tree would certify as caught up.
    val mark = session.readMark.current()
    val budget = WaitBudget("act tree", session.device, ACT_TREE_BUDGET_MS, idleCapMs)
    val dump =
        BestEffort.orNull({ Log.w(TAG, "the post-gesture dump failed; answering ok", it) }) {
            settledDump(session.device, budget, traverse)
        }
    budget.report()
    return if (dump == null) {
        textAnswer(OK_STATUS, "ok\n", published)
    } else {
        val headers = published + (READ_MARK_HEADER to mark.toString()) + dump.headers()
        Answer(OK_STATUS, HIERARCHY_CONTENT_TYPE, dump.xml, headers)
    }
}

// [ACT_PUBLISH_HEADER] naming the event that postdates `injectedAt`, or no header when none came.
//
// The question the host cannot answer for itself: *has the gesture just injected already reached
// the accessibility tree?* Answering it here is the point — this session is already observing the
// event stream the answer lives in ([ReadMark]), where the host can only infer it by re-reading
// trees a round trip away. A host told "yes" needs no read-lag barrier for this gesture at all;
// one told nothing arms it exactly as before (BE-0339 Unit 5).
//
// Absence is the honest answer for both causes it cannot separate — a gesture that published
// nothing because it moved no frame, and one whose publish outran [ACT_PUBLISH_BUDGET_MS] — and
// it is also what an older server without this header returns, so the host needs no version
// negotiation to read it: a header is a confirmation and nothing else is.
//
// `injectedAt` is taken *before* the injection, not after, which is the same mark the host's own
// barrier anchors on (`AdbDriver._capture_mark`, BE-0332 Unit 3) and confirms the same thing it
// does: an accessibility event postdates the gesture, not that the particular property a step
// reads has been republished. Taking it after would drop an event a still-running injection
// already published — a press-and-hold occupies its whole duration inside the call — and report
// unconfirmed for a gesture that had in fact landed.
private fun publishHeader(
    readMark: ReadMark,
    injectedAt: Long,
): Map<String, String> {
    readMark.awaitPostdate(injectedAt.toDouble(), ACT_PUBLISH_BUDGET_MS)
    val published = readMark.current()
    return if (published > injectedAt) mapOf(ACT_PUBLISH_HEADER to published.toString()) else emptyMap()
}

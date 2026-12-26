package dev.bajutsu.android.server

import android.os.SystemClock
import android.view.accessibility.AccessibilityEvent
import java.util.concurrent.TimeUnit
import java.util.concurrent.locks.ReentrantLock
import kotlin.concurrent.withLock

// Bounds on the two event records, so a header stays a header: a handful of windows are ever on screen,
// and a fixture's change publishes a few events, not dozens.
private const val EVICTION_WINDOWS_MAX = 16
private const val EVENT_LOG_MAX = 64

// The event types the platform cache (`AccessibilityCache.onAccessibilityEvent`, API 34) evicts
// no node for at all. Classification is conservative by listing the exceptions rather than the
// evictions: an unlisted, future, or misjudged type counts as evicting, so a mistake here fails
// a verification fixture as invalid and never certifies a stale read. A click is *not* here:
// the platform refreshes a click's source node, as it does a text or selection change's.
private val NON_EVICTING_EVENT_TYPES =
    setOf(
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
internal class ReadMark {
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
    fun record(event: AccessibilityEvent) =
        lock.withLock {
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
    fun evictionsHeader(): String =
        lock.withLock {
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
    fun awaitPostdate(
        since: Double,
        budgetMs: Long,
    ) = lock.withLock {
        var remaining = TimeUnit.MILLISECONDS.toNanos(budgetMs)
        while (eventTime.toDouble() <= since && remaining > 0L) {
            remaining = advanced.awaitNanos(remaining)
        }
    }
}

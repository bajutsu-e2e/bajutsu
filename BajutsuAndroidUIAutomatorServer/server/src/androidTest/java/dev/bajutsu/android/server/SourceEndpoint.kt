package dev.bajutsu.android.server

// The response header GET /source stamps with the read mark (BE-0332 Unit 3): the device-clock
// time of the newest accessibility event observed as of the served dump. Kept in sync with the
// host side (`bajutsu/common/backend_cli/adb_resident/_functions.py` `_READ_MARK_HEADER`).
internal const val READ_MARK_HEADER = "X-Bajutsu-Read-Mark"

// The response header GET /source stamps with each opted-in view's own `View.getZ()`
// (BE-0355 Unit 3). Carried in a header for the same reason the read mark is: the XML body
// stays byte-identical to `uiautomator dump`'s, so `parse_hierarchy` is unchanged. Kept in
// sync with the host side (`bajutsu/common/backend_cli/adb_resident/_functions.py` `_NATIVE_Z_HEADER`).
private const val NATIVE_Z_HEADER = "X-Bajutsu-Native-Z"

// The response headers GET /source?events=1 stamps with [ReadMark]'s event records (BE-0490 Unit 3):
// the newest cache-evicting event per window, and the bounded log of recent event types. Read
// by the on-device verification (`tests/test_cache_drop_ondevice_android.py`), not by the
// driver, which neither needs nor parses them.
private const val EVICT_MARK_HEADER = "X-Bajutsu-Evict-Mark"
private const val EVENT_LOG_HEADER = "X-Bajutsu-Event-Log"

/** Answer `GET /source`: the settled hierarchy, with the read mark and any readings the host asked for. */
internal fun answerSource(
    session: Session,
    request: Request,
): Answer {
    // dumpWindowHierarchy traverses every window, so this XML also carries the SystemUI status
    // bar (clock, wifi, battery, notification icons — 29 nodes) that the platform `uiautomator
    // dump` omits by scoping to the active window. `parse_hierarchy` parses the format unchanged.
    val budget = WaitBudget("source", session.device, request.budgetMs(), request.idleCapMs())
    session.awaitCurrentScreen(request, budget)
    // Snapshot the read mark *before* the settle: the invariant the host relies on is
    // `mark > actuation_mark` ⟹ body is post-gesture, and that holds only when the body is at
    // least as fresh as the mark. `settledDump` returns its *last* dump, so any event landing
    // during the settle only makes the body fresher than this mark — the mark still *undercounts*
    // events relative to the body, and the host waits for a fresher read rather than trusting a
    // stale one. Reading the mark after the settle would instead let such an event push the mark
    // above the body's freshness, certifying a stale tree as caught up. In the mark path
    // `awaitPostdate` has already advanced `current()` past `since`, so this undercount never
    // drops the mark back below the actuation it must clear.
    val mark = session.readMark.current()
    val dump = settledDump(session.device, budget, request.readsByTraversal())
    budget.report()
    val headers = mutableMapOf(READ_MARK_HEADER to mark.toString())
    headers.putAll(dump.headers())
    // Only when the host asked, like `nativeZ` below: the records serve a verification run, and
    // the log alone runs to kilobytes that no driver read parses. Taken after the settle, unlike
    // the read mark: they describe what reached the cache up to the served body, and an event
    // counted past it only makes a verification read stricter.
    if (request.param("events") == "1") {
        headers[EVICT_MARK_HEADER] = session.readMark.evictionsHeader()
        headers[EVENT_LOG_HEADER] = session.readMark.eventLogHeader()
    }
    // Only when the host asked (BE-0407 unit 18). The walk covers every node on every read —
    // 20-100ms — and answers nothing at all for an app that opted no view into `nativeZ`, which
    // is every app but the ones BE-0355 was built for. The host asks on behalf of a target that
    // says so in its own config, so the cost lands on the runs that read the value and on no
    // others; an older host that never sends the parameter simply stops paying for a reading it
    // was already discarding.
    if (request.param("nativeZ") == "1") {
        nativeZHeader(session.device)?.let { headers[NATIVE_Z_HEADER] = it }
    }
    return Answer(OK_STATUS, HIERARCHY_CONTENT_TYPE, dump.xml, headers)
}

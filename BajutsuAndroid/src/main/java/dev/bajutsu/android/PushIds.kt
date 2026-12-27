package dev.bajutsu.android

/** Where the last posted push's id is kept; it has to outlive the app process. */
internal interface PushIdStore {
    var lastId: Int
}

/**
 * The id for the next posted push, from which its notification id and its `PendingIntent` request
 * code come. Both can outlive the app process (a crash or a low-memory kill, though not a force-stop), so a
 * repeated id would replace the earlier notification and rewrite its extras.
 */
internal fun nextPushId(store: PushIdStore): Int = (store.lastId + 1).also { store.lastId = it }

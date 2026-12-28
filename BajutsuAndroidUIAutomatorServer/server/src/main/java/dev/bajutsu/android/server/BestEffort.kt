package dev.bajutsu.android.server

/**
 * For a read the reply can do without. A gesture that landed must still be answered, or the host can
 * only report that it may or may not have landed.
 *
 * Lives in the main source set so the JVM unit tests can reach it without a device.
 */
object BestEffort {
    /**
     * `read`'s result, or null after `onFailure` has been told why it threw. Whatever it threw, the
     * reply goes out without the read, so catching anything narrower would not do.
     */
    @Suppress("TooGenericExceptionCaught")
    fun <T> orNull(
        onFailure: (Exception) -> Unit,
        read: () -> T,
    ): T? =
        try {
            read()
        } catch (e: Exception) {
            onFailure(e)
            null
        }
}

package android.util

/**
 * Stands in for Android's logger, which the JVM does not have.
 *
 * `w` is the name Android's `Log` declares, which the code under test links against.
 */
@Suppress("FunctionMinLength")
object Log {
    /** Prints a warning. */
    @JvmStatic
    fun w(
        tag: String,
        message: String,
    ): Int = 0.also { println("$tag: $message") }

    /** Prints a warning and its cause. */
    @JvmStatic
    fun w(
        tag: String,
        message: String,
        error: Throwable,
    ): Int = 0.also { println("$tag: $message: $error") }
}

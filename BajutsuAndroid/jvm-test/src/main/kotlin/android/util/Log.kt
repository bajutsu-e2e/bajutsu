package android.util

/** Stands in for Android's logger, which the JVM does not have. */
object Log {
    @JvmStatic
    fun w(tag: String, message: String): Int = 0.also { println("$tag: $message") }

    @JvmStatic
    fun w(tag: String, message: String, error: Throwable): Int = 0.also { println("$tag: $message: $error") }
}

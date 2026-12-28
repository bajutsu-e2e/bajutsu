package dev.bajutsu.android.server

/**
 * Which node `/type` and `/keys` may enter text into.
 *
 * Lives in the main source set for the reason [Place] does: the JVM unit tests can reach it.
 */
object InputFocus {
    /**
     * Whether a freshly read node takes the text. Being editable is not enough: the accessibility
     * cache's input-focus position can stay on a field that no longer holds focus (#2385).
     */
    fun holdsTextEntry(
        editable: Boolean,
        focused: Boolean,
    ): Boolean = editable && focused
}

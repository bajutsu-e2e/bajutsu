package dev.bajutsu.android.server

/**
 * One contact held still for a stated time: down, wait, up.
 *
 * Injected event by event because `UiDevice` has no press-and-hold, and a zero-length
 * `UiDevice.swipe` paces its steps at its own interval, so a step count cannot state a duration.
 *
 * Lives in the main source set rather than beside the server in `androidTest`, so the JVM unit tests
 * can reach it without a device.
 */
object PressAndHold {
    /** Which event of the gesture [inject] asks its sender for. */
    enum class Phase {
        /** The finger touches the screen. */
        DOWN,

        /** The finger lifts. */
        UP,

        /** The platform is told to drop a contact whose lift it refused. */
        CANCEL,
    }

    /**
     * Press, hold for [durationMs], lift. [send] injects one phase stamped with the given event time
     * and reports whether the platform accepted it.
     *
     * @return true only when both the press and the lift were accepted. A rejected lift is followed by
     *   a cancel, so a refused gesture does not leave a finger on the screen.
     */
    fun inject(
        durationMs: Long,
        now: () -> Long,
        sleep: (Long) -> Unit,
        send: (phase: Phase, downTime: Long, eventTime: Long) -> Boolean,
    ): Boolean {
        val held = durationMs.coerceAtLeast(0)
        val down = now()
        if (!send(Phase.DOWN, down, down)) return false
        // The gesture's own duration, not a wait on any condition.
        sleep(held)
        val lifted = send(Phase.UP, down, down + held)
        if (!lifted) send(Phase.CANCEL, down, down + held)
        return lifted
    }
}

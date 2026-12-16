/// When the last actuation happened, for the executor's fast poll window.
///
/// A class so the non-mutating step functions can update it.
internal final class StepClock {
    internal var lastActuation: UInt64?

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}

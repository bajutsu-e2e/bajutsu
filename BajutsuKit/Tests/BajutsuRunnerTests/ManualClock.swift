import Foundation

/// A clock the tests move by hand, so the pacing is checked without sleeping.
internal final class ManualClock: @unchecked Sendable {
    internal var now: TimeInterval = 100

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}

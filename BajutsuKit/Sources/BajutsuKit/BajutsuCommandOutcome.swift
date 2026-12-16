import Foundation

#if BAJUTSU_ENABLE_CONTROL_CHANNEL

    /// What the app has to say about one command it drained (BE-0365).
    ///
    /// `applied` and `reason` are separate because "applied it" and "drained it and could not apply
    /// it" must not reach bajutsu's acknowledgement wait as the same message: the wait fails at once on
    /// the second, quoting the reason, instead of timing out blind (BE-0365 unit 3).
    internal struct BajutsuCommandOutcome {
        internal static let accepted = Self(applied: true, reason: "")

        internal let applied: Bool
        internal let reason: String

        internal static func refused(_ reason: String) -> Self {
            Self(applied: false, reason: reason)
        }
    }

#endif

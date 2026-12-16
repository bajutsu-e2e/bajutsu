import Foundation

/// Timings the fast tap routes share.
internal enum TapTiming {
    /// The gap between the touches of a multi-tap on the fast routes: well inside the system's
    /// double-tap interval, and long enough that the two touches are two, not one bounced touch.
    internal static let multiTapGap: TimeInterval = 0.06
}

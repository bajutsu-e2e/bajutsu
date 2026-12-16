import Foundation

/// One recorded call on the fake provider.
internal struct TapCall {
    internal let backingElement: AnyObject
    internal let taps: Int
    internal let duration: TimeInterval
}

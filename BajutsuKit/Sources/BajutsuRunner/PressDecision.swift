import Foundation

/// What the pacing memo lets a resolving read do with a showing it found.
internal enum PressDecision: Equatable {
    case press
    /// Past the tap ceiling, or declined as a changed screen: press it no more.
    case stop
    /// Pressed inside the re-tap delay already; leave it for a later request.
    case withhold
}

import Foundation

/// The result of entering or leaving another app's foreground.
public enum AppActivationResult {
    /// `activate()` was called but the target never reached `.runningForeground` within the bounded
    /// poll — a slow-to-launch installed app, most often (a cold launch, a permission prompt).
    /// Distinct from `TapResult` because no element resolution is involved; nothing was queried or
    /// acted on. Does NOT cover every failure mode: a bundle id that is not installed at all is not
    /// guaranteed to reach this case rather than leaving `.activate()` itself never returning.
    case notForeground
    // Public case name: renaming it would break the API.
    /// `activate()` was called and the target's `.state` reached `.runningForeground` within the
    /// bounded poll.
    case ok  // swiftlint:disable:this identifier_name
}

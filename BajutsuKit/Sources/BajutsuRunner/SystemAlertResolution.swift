import Foundation

/// What `POST /systemAlert/resolve` did with the alert showing (BE-0461 Unit 3).
internal enum SystemAlertResolution: Sendable {
    /// No SpringBoard alert is showing.
    case absent
    /// A native rule identified the alert and the runner pressed its button.
    case answered
    /// The alert showing no longer offers the label set the step read, so nothing was pressed.
    case changed
    /// A rule identified the alert but nothing landed: the pacing memo withheld or stopped the
    /// press, or the press itself was refused.
    case pending
    /// An alert is showing and no rule identifies it; recorded *unidentified* when the policy governs.
    case unidentified
}

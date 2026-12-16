import Foundation

/// A screen's identity for the changed-screen decline: labels and identifiers, not frames, so an
/// animation settling a few pixels does not read as a new screen.
internal struct TreeSignatureEntry: Equatable {
    internal let label: String?
    internal let identifier: String?
}

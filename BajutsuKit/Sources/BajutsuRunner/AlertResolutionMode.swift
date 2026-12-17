import Foundation

/// How much of the alert resolution a `GET /elements` runs (BE-0461 Unit 2).
internal enum AlertResolutionMode {
    /// SpringBoard check, snapshot, in-tree pass.
    case full
    /// Snapshot and in-tree pass only: a `handleSystemAlert` step's own reads, which must leave the
    /// step's SpringBoard alert to the step (BE-0461 Unit 3).
    case inTree
}

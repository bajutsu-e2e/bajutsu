import Foundation

/// The result of simulating, or clearing, the device's location (BE-0475).
public enum LocationResult: Sendable, Equatable {
    /// The assignment raised. Kept apart from `unsupported`, so the host neither falls back to simctl
    /// nor blames the iOS / Xcode floor for a runner fault.
    case failed
    // Public case name: renaming it would break the API.
    /// `XCUIDevice.shared.location` was assigned.
    case ok  // swiftlint:disable:this identifier_name
    /// The device runs an iOS before 16.4, or the runner was built with a toolchain older than
    /// Xcode 16.3; either way `XCUIDevice.location` does not exist.
    case unsupported
}

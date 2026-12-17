import Foundation

/// The result of posing, or reading, the hinge of a foldable Simulator (BE-0582).
public enum PostureResult: Sendable, Equatable {
    /// The call raised or recorded a failure. Kept apart from `unsupported`, so the host does not
    /// blame the runtime floor for a runner fault. Carries the reason.
    case failed(String)
    // Public case name: renaming it would break the API.
    /// The hinge was set or read; `angle` is what `XCUIDevice.shared.hinge` reports, in degrees.
    case ok(angle: Double)  // swiftlint:disable:this identifier_name
    /// The device has no hinge, the runtime predates the hinge setter (iOS 27.3), or the runner
    /// was built with a toolchain that does not declare `XCUIHinge`. Carries the reason.
    case unsupported(String)
}

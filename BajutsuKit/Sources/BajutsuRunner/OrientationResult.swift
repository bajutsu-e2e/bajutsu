import Foundation

/// The result of rotating, or reading, the device (BE-0585).
public enum OrientationResult: Sendable, Equatable {
    /// The call raised or recorded a failure. Carries the reason.
    case failed(String)
    // Public case name: renaming it would break the API.
    /// `orientation` is the device's, or `unknown` outside the four names; the size is the app
    /// window's, in points. `foldable` marks a device whose inner display is wider than tall in
    /// portrait, so the size alone does not say which way the device is held.
    case ok(orientation: String, width: Double, height: Double, foldable: Bool)
    // swiftlint:disable:previous identifier_name
}

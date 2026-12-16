import Foundation

/// The result of rotating, or reading, the device (BE-0585).
public enum OrientationResult: Sendable, Equatable {
    /// The call raised or recorded a failure. Carries the reason.
    case failed(String)
    // The case name and its flat associated values are public API the Runner constructs.
    /// `orientation` is the device's, or `unknown` outside the four names; the size is the app
    /// window's, in points. `foldable` marks a device whose inner display is wider than tall in
    /// portrait, so the size alone does not say which way the device is held. `interface` is the
    /// app's UI orientation, nil when unreadable, and `turnsUpsideDown` marks an iPad: a half turn
    /// keeps the size, so only these two show whether the UI followed it.
    case ok(  // swiftlint:disable:this identifier_name enum_case_associated_values_count
        orientation: String,
        width: Double,
        height: Double,
        foldable: Bool,
        interface: String? = nil,
        turnsUpsideDown: Bool = false
    )
}

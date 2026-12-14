import Foundation

/// `XCUIApplication.State`, mirrored into the runner's own vocabulary so `ElementProviding` stays
/// free of XCTest — the same separation every other type on this protocol keeps (BE-0424).
public enum AppRunState: String, Sendable {
    // Each raw value equals its case name, which `redundant_string_enum_value` forbids spelling out.
    // swiftlint:disable:next explicit_enum_raw_value
    case notRunning, runningBackground, runningBackgroundSuspended, runningForeground, unknown
}

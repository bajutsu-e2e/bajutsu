import Foundation

/// A device orientation a scenario can name, meaning what it means to `XCUIDevice` (BE-0585).
public enum DeviceOrientationName: String, Sendable, Equatable {
    // Each raw value equals its case name, which `redundant_string_enum_value` forbids spelling out.
    // swiftlint:disable:next explicit_enum_raw_value
    case landscapeLeft, landscapeRight, portrait, portraitUpsideDown
}

import Foundation

/// The two places a declared prompt can show (`ResolvedAlertRule.native` / `.in_tree` on the
/// Python side).
public enum AlertSurface: String, Sendable, Equatable {
    // Each raw value equals its case name, which `redundant_string_enum_value` forbids spelling out.
    // swiftlint:disable:next explicit_enum_raw_value
    case inTree, native
}

/// One bundled assertion.
internal struct AssertSpec: Equatable {
    // Each raw value is the case name, which `redundant_string_enum_value` forbids spelling out.
    internal enum Kind: String {
        // swiftlint:disable:next explicit_enum_raw_value
        case count
        // swiftlint:disable:next explicit_enum_raw_value
        case disabled
        // swiftlint:disable:next explicit_enum_raw_value
        case enabled
        // swiftlint:disable:next explicit_enum_raw_value
        case exists
        // swiftlint:disable:next explicit_enum_raw_value
        case label
        // swiftlint:disable:next explicit_enum_raw_value
        case selected
        // swiftlint:disable:next explicit_enum_raw_value
        case value
    }

    internal enum TextOp: Equatable {
        case contains(String)
        case equals(String)
        case matches(String)
    }

    internal enum CountOp: Equatable {
        case atLeast(Int)
        case atMost(Int)
        case equals(Int)
    }

    internal var kind: Kind
    internal var selector: SelectorSpec
    internal var negate: Bool = false
    internal var text: TextOp?
    internal var count: CountOp?
}

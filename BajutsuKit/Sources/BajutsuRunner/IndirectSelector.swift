/// Boxes the recursive `within` so `SelectorSpec` can stay a struct.
public final class IndirectSelector: Equatable {
    /// The boxed selector.
    public let selector: SelectorSpec

    /// Boxes *selector*.
    public init(_ selector: SelectorSpec) {
        self.selector = selector
    }

    /// Whether the two boxes hold equal selectors.
    public static func == (lhs: IndirectSelector, rhs: IndirectSelector) -> Bool {
        lhs.selector == rhs.selector
    }

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}

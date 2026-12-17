/// The fields of one element a selector reads — the same five `resolve_unique` keys on.
public struct ResolvableElement: Equatable {
    /// The accessibility identifier.
    public var identifier: String?
    /// The accessibility label.
    public var label: String?
    /// The accessibility value.
    public var value: String?
    /// The normalized trait names.
    public var traits: [String]
    /// x, y, width, height in points.
    public var frame: [Double]

    /// Creates an element from its five attributes.
    public init(identifier: String?, label: String?, value: String?, traits: [String], frame: [Double]) {
        self.identifier = identifier
        self.label = label
        self.value = value
        self.traits = traits
        self.frame = frame
    }

    /// Code-point equality, as the host's `Element` compares, so a wait that diffs two reads agrees
    /// with the host on whether the screen changed.
    public static func == (lhs: Self, rhs: Self) -> Bool {
        sameText(lhs.identifier, rhs.identifier) && sameText(lhs.label, rhs.label)
            && sameText(lhs.value, rhs.value) && lhs.frame == rhs.frame
            && lhs.traits.count == rhs.traits.count
            && zip(lhs.traits, rhs.traits).allSatisfy { sameText($0, $1) }
    }
}

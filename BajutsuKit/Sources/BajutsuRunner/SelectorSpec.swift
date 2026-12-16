// Nil leaves a field unconstrained, while an empty list matches nothing, so the two stay distinct.
/// The wire `Selector` of the device-side step-execution protocol (BE-0408), in the runner's own
/// vocabulary.
///
/// `id` / `idMatches` are always candidate lists here: a bare string on the wire is a
/// one-element list (BE-0221). Nil leaves a field unconstrained, while an empty list matches
/// nothing, so the two stay distinct.
public struct SelectorSpec: Equatable {
    /// The identifier candidates.
    public var id: [String]?  // swiftlint:disable:this discouraged_optional_collection
    /// The identifier glob candidates.
    public var idMatches: [String]?  // swiftlint:disable:this discouraged_optional_collection
    /// The exact label.
    public var label: String?
    /// The label pattern.
    public var labelMatches: String?
    /// The traits an element must all carry.
    public var traits: [String]?  // swiftlint:disable:this discouraged_optional_collection
    /// The exact value.
    public var value: String?
    /// The selector whose frames an element must lie in.
    public var within: IndirectSelector?
    /// Which of the candidates to take.
    public var index: Int?

    /// Creates a selector; every field left out does not constrain the match.
    public init(
        id: [String]? = nil,  // swiftlint:disable:this discouraged_optional_collection
        idMatches: [String]? = nil,  // swiftlint:disable:this discouraged_optional_collection
        label: String? = nil,
        labelMatches: String? = nil,
        traits: [String]? = nil,  // swiftlint:disable:this discouraged_optional_collection
        value: String? = nil,
        within: Self? = nil,
        index: Int? = nil
    ) {
        self.id = id
        self.idMatches = idMatches
        self.label = label
        self.labelMatches = labelMatches
        self.traits = traits
        self.value = value
        self.within = within.map(IndirectSelector.init)
        self.index = index
    }
}

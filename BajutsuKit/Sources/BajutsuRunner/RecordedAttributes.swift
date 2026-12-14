import Foundation

/// The attributes recorded for an element at snapshot time, re-checked before actuation.
///
/// Re-deriving by position path alone could land on a different element after a sibling-order change,
/// so these are the guard that keeps BE-0019's "never silently act on whatever now matches" true —
/// upgrading stale detection from the generation-only handle scheme to a same-generation attribute match.
/// `value` and `frame` are deliberately excluded from that match: a slider or text field's value, and an
/// element's frame while the UI is still settling, both legitimately change between the snapshot and the
/// tap, so matching on either would flag a still-valid element as stale (frame: BE-0287). Both are still
/// carried here because the flat-query fallback needs them: `resolvableMatchingIndex` compares candidates
/// *against one another* on value and frame to tell one control registered twice from two controls
/// sharing an identity. It is only the recorded-against-live match `attributesMatch` performs that leaves
/// them out.
public struct RecordedAttributes {
    /// The accessibility identifier, nil when the element has none.
    public let identifier: String?
    /// The accessibility label.
    public let label: String?
    /// The accessibility value.
    public let value: String?
    /// The normalized trait names.
    public let traits: [String]
    /// The frame in screen points.
    public let frame: ElementFrame

    /// Records the attributes read at snapshot time.
    public init(
        identifier: String?,
        label: String?,
        value: String?,
        traits: [String],
        frame: ElementFrame
    ) {
        self.identifier = identifier
        self.label = label
        self.value = value
        self.traits = traits
        self.frame = frame
    }
}

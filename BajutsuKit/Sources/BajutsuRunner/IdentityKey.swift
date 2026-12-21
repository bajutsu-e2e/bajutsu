import Foundation

/// The fields `attributesMatch` compares, as a hashable key.
internal struct IdentityKey: Hashable {
    internal let identifier: String?
    internal let label: String?
    internal let traits: [String]

    internal init(_ recorded: RecordedAttributes) {
        self.identifier = recorded.identifier
        self.label = recorded.label
        self.traits = recorded.traits
    }
}

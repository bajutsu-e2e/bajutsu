import Foundation

/// One showing, as the runner identifies it across requests: a native rule by its identifying
/// labels, an in-tree prompt by the label it taps.
///
/// An in-tree showing is keyed on the tapped label rather than the rule because `savePassword`'s
/// nested shapes all tap "Not Now", and a fading sheet read with a subset of its buttons matches the
/// narrower sibling — a per-rule key would tap that sibling again inside the re-tap delay (BE-0461).
internal struct ShowingKey: Hashable {
    internal let surface: AlertSurface
    internal let name: [String]

    internal static func of(_ rule: InterruptionRule) -> Self {
        switch rule.surface {
        case .native:
            return Self(surface: .native, name: rule.identify.sorted())

        case .inTree:
            return Self(surface: .inTree, name: [rule.tap])
        }
    }
}

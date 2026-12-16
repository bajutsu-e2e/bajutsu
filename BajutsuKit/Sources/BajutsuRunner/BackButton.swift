import Foundation

/// UIKit's navigation bar back button, on the iOS versions that leave it unidentified.
///
/// iOS 26 identifies the control `BackButton`, which is what the host's `back` step selects
/// (`OS_BACK_BUTTON` in `bajutsu/common/drivers/base/_shared.py`). Measured on iOS 18.6, it carries
/// no identifier, and its label is the previous screen's title, so neither field selects it. What
/// does is the accessibility trait bit UIKit sets on it and on no app-provided bar button, including
/// one that draws a chevron and reads "Back". Position is no substitute: a right-to-left layout moves
/// the control to the other edge.
public enum BackButton {
    /// iOS 26's own identifier, adopted as the cross-version one.
    public static let identifier: String = "BackButton"
    /// `UIAccessibilityTraitBackButton`.
    ///
    /// UIKit does not publish it, so a future iOS dropping it
    /// leaves the control unidentified and `back` failing with no match, never tapping another one.
    internal static let traitBit: UInt64 = 1 << 27

    /// Whether a snapshot node's raw accessibility trait mask marks it as the back button.
    public static func isMarked(rawTraits: UInt64) -> Bool {
        rawTraits & traitBit != 0
    }
}

/// Report an unidentified back button under `BackButton.identifier`.
///
/// Only the reported identity changes, as in `normalizeBrowserChrome`: the `backingElement` passes
/// through, so the runner re-checks the live element against what the platform says about it.
///
/// - Parameters:
///   - elements: the app's flattened tree, as `flattenSnapshot` produced it from `root`.
///   - root: the same tree, unflattened — the trait that marks the control is not on the flat list.
/// - Returns: *elements*, with an unidentified back button carrying `BackButton.identifier`.
public func normalizeBackButton(
    _ elements: [ElementSnapshot],
    root: SnapshotNode
) -> [ElementSnapshot] {
    let marked: [PositionPath] = unidentifiedBackButtonPaths(in: root, at: [])
    guard !marked.isEmpty else {
        return elements
    }
    return elements.map { element in
        guard let backing = element.backingElement as? PositionPathBacking,
            marked.contains(backing.path)
        else {
            return element
        }
        return ElementSnapshot(
            identifier: BackButton.identifier,
            label: element.label,
            value: element.value,
            traits: element.traits,
            frame: element.frame,
            backingElement: element.backingElement
        )
    }
}

private func unidentifiedBackButtonPaths(
    in node: SnapshotNode,
    at path: PositionPath
) -> [PositionPath] {
    node.nodeChildren.enumerated().flatMap { index, child in
        let childPath: PositionPath = path + [index]
        let own: [PositionPath] = child.nodeIsBackButton && child.nodeIdentifier == nil ? [childPath] : []
        return own + unidentifiedBackButtonPaths(in: child, at: childPath)
    }
}

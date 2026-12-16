import BajutsuRunner
import XCTest

/// The selector-facing attributes of a raw `XCElementSnapshot`, read by key, for the reduced
/// snapshot `queryResolvableElements` requests (BE-0409), which comes back without the
/// `XCUIElementSnapshot` wrapper `SnapshotNodeAdapter` reads; normalized the same way.
internal struct RawSnapshotNode: SnapshotNode {
    private let node: NSObject

    internal var nodeIdentifier: String? { self.string("identifier") }
    internal var nodeLabel: String? { self.string("label") }
    internal var nodeValue: String? { self.node.value(forKey: "value") as? String }
    internal var nodeTraits: [String] {
        let raw: UInt = (self.node.value(forKey: "elementType") as? UInt) ?? 0
        return traitTokens(
            elementType: XCUIElement.ElementType(rawValue: raw) ?? .any,
            isEnabled: (self.node.value(forKey: "enabled") as? Bool) ?? true,
            isSelected: (self.node.value(forKey: "selected") as? Bool) ?? false
        )
    }
    internal var nodeFrame: ElementFrame {
        frameTuple((self.node.value(forKey: "frame") as? CGRect) ?? .zero)
    }
    internal var nodeChildren: [SnapshotNode] {
        ((self.node.value(forKey: "children") as? [NSObject]) ?? []).map(Self.init)
    }
    // The reduced request asks for the trait mask, so this read agrees with the full one's.
    internal var nodeIsBackButton: Bool { isMarkedBackButton(self.node) }

    internal init(_ node: NSObject) {
        self.node = node
    }

    private func string(_ key: String) -> String? {
        (self.node.value(forKey: key) as? String).flatMap { $0.isEmpty ? nil : $0 }
    }
}

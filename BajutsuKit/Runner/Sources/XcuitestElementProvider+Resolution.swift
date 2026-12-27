import BajutsuRunner
import XCTest

extension XcuitestElementProvider {
    // MARK: - Helpers

    /// Recover the live `XCUIElement` for a snapshot backing, or nil if the screen no longer matches.
    ///
    /// The recorded position path is the primary path: it is a single element resolution, not a
    /// re-walk of the whole tree, so it keeps the per-interaction cost off the ~600-round-trip scale
    /// the class's one-`snapshot()` design (BE-0105) exists to avoid. When it resolves and the
    /// attributes still match, that element wins.
    ///
    /// A narrow flat query is the recovery step, reached only when the position path fails — the
    /// element moved, or its snapshot child indices cannot be replayed through a live hierarchy with
    /// different system-owned wrapper nodes, as happens for the iOS Save Password sheet and for a
    /// presented `UIAlertController`. The query must yield one identity match, or several that also
    /// agree on value and frame — XCUITest registers an alert's button twice at one place, and that
    /// pair is one control rather than an ambiguity. Matches that disagree on either, and anonymous
    /// elements, have no identity to recover by, so a position-path miss on them is a genuine stale.
    /// A backing the snapshot itself saw beside a distinct twin never reaches that query: identity
    /// alone cannot tell the survivor of such a pair from its twin, so that miss is a stale too.
    /// Frame is deliberately excluded from the recorded-against-live identity check (BE-0287), and
    /// value with it, for its own reason — a slider or text field legitimately changes value between
    /// the snapshot and the tap; both decide only between candidates read from one live query.
    internal func liveElement(for backing: PositionPathBacking) -> XCUIElement? {
        let root: XCUIApplication = self.application(for: backing.root)
        let candidate: XCUIElement = self.element(at: backing.path, from: root)
        // One `XCUIElement.snapshot()` (BE-0407 Unit 7) stands in for the `exists` check and every attribute
        // this compares against `backing.recorded`: a snapshot throws exactly where `exists` would
        // read false, and its properties are already in hand rather than each its own round trip —
        // the ~7 XCUITest round trips this resolution used to cost on every normal-path actuation.
        if let snapshot = self.pathSnapshot(candidate),
            attributesMatch(
                recorded: backing.recorded,
                current: self.recordedAttributes(of: snapshot, includingValue: false)
            )
        {
            return candidate
        }
        return self.uniquelyIdentifiedElement(for: backing, in: root)
    }

    /// `liveElement(for:)`, keeping the snapshot it verified against so a fast tap reads the frame
    /// and hit point without a second round trip (BE-0409).
    internal func liveElementWithSnapshot(
        for backing: PositionPathBacking
    ) -> (element: XCUIElement, snapshot: any XCUIElementSnapshot)? {
        let root: XCUIApplication = self.application(for: backing.root)
        let candidate: XCUIElement = self.element(at: backing.path, from: root)
        if let snapshot = self.pathSnapshot(candidate),
            attributesMatch(
                recorded: backing.recorded,
                current: self.recordedAttributes(of: snapshot, includingValue: false)
            )
        {
            return (candidate, snapshot)
        }
        guard let found = self.uniquelyIdentifiedElement(for: backing, in: root),
            let snapshot = try? found.snapshot()
        else { return nil }
        return (found, snapshot)
    }

    /// *element*'s snapshot, or nil when its position path reaches no element.
    ///
    /// `exists` answers from one resolution of the query, where `snapshot()` first retries a query
    /// that matches nothing for about two seconds. The path comes from a tree read moments ago, so a
    /// miss is a path XCUITest's query walks differently, which waiting does not change, and the
    /// identity fallback after it finds the element: a presented sheet's Close button is one.
    ///
    /// Public API in every tap synthesis mode, so `public` calls no private symbol. The snapshot's hit
    /// point is then in the app's own points, which the fast routes take: a snapshot read through
    /// XCUITest's private query call reports it in the portrait screen's points instead, and a fast
    /// tap on a rotated app would land elsewhere (BE-0409).
    private func pathSnapshot(_ element: XCUIElement) -> (any XCUIElementSnapshot)? {
        guard element.exists else {
            return nil
        }
        return try? element.snapshot()
    }

    /// The application handle an element's position path is relative to (BE-0396).
    ///
    /// Both recovery
    /// steps below must query the same one the snapshot was read from: the app's own tree does not
    /// carry the browser's elements from iOS 26, so resolving a browser element against it would
    /// report a perfectly live control as stale.
    private func application(for root: ElementRoot) -> XCUIApplication {
        switch root {
        case .app:
            return self.app

        case .safariViewService:
            return self.safariViewService
        }
    }

    /// Resolve one semantic identity without depending on snapshot hierarchy shape.
    ///
    /// Refuses an element the snapshot saw with a distinct twin: once either twin is gone the survivor
    /// still matches by identity, yet nothing here can tell which of the two it is, so the honest
    /// answer is stale — including for the twin that is in fact the one still on screen.
    private func uniquelyIdentifiedElement(
        for backing: PositionPathBacking,
        in root: XCUIApplication
    ) -> XCUIElement? {
        let recorded: RecordedAttributes = backing.recorded
        guard !backing.hasDistinctTwin else {
            return nil
        }
        guard recorded.identifier != nil || recorded.label != nil else {
            return nil
        }
        var query: XCUIElementQuery = root.descendants(matching: .any)
        if let identifier = recorded.identifier {
            query = query.matching(identifier: identifier)
        }
        if let label = recorded.label {
            query = query.matching(NSPredicate(format: "label == %@", label))
        }
        let candidates: [XCUIElement] = query.allElementsBoundByIndex.filter(\.exists)
        let attributes: [RecordedAttributes] = candidates.map { self.recordedAttributes(of: $0, includingValue: true) }
        guard let index = resolvableMatchingIndex(recorded: recorded, candidates: attributes) else {
            return nil
        }
        return candidates[index]
    }

    /// Read the identity fields for the flat-query recovery path (`uniquelyIdentifiedElement`) — the
    /// rare case, reached only once the position path has already missed.
    ///
    /// Always called with `includingValue: true` there: `resolvableMatchingIndex`'s group check needs
    /// `value` alongside identifier/label/traits/frame, the same fields the host's
    /// `_collapse_identical_duplicates` keys on. `includingValue` carries no default on purpose, so a
    /// caller states its choice and the compiler asks a new one rather than silently reporting `value`
    /// as `nil` throughout — which `resolvableMatchingIndex` would read as every candidate agreeing,
    /// collapsing the ambiguity the field exists to preserve. Unlike `identifier` and `label`, `value`
    /// is read straight off the optional rather than through `nonEmpty`: the host's key keeps an
    /// absent value and an empty one apart (the reply omits the key entirely for `nil`, so Python sees
    /// `None` against `""`), and `flattenSnapshot` records it unnormalized as well. Normalizing here
    /// alone would collapse a pair those two keep apart.
    ///
    /// Each property here is its own XCUITest round trip on a live `XCUIElement` — acceptable on this
    /// path since it runs only on a position-path miss, unlike the overload below that the common,
    /// normal-path resolution uses instead.
    private func recordedAttributes(
        of element: XCUIElement,
        includingValue: Bool
    ) -> RecordedAttributes {
        RecordedAttributes(
            identifier: nonEmpty(element.identifier),
            label: nonEmpty(element.label),
            value: includingValue ? element.value as? String : nil,
            traits: traitTokens(
                elementType: element.elementType,
                isEnabled: element.isEnabled,
                isSelected: element.isSelected
            ),
            frame: frameTuple(element.frame)
        )
    }

    /// The same identity fields, off an already-fetched `XCUIElement.snapshot()` (BE-0407 Unit 7) rather than a
    /// live `XCUIElement` — every field below is already in hand, at the cost of the one round trip
    /// the snapshot itself paid, rather than one round trip per property. `liveElement(for:)` calls
    /// this with `includingValue: false` on every actuation that resolves normally: the
    /// recorded-against-live identity check deliberately excludes `value` (a slider or text field
    /// legitimately changes value between the snapshot and the tap), so there is nothing for a caller
    /// on this path to ask for — unlike the flat-query recovery overload above, this one is never
    /// called with `true`.
    private func recordedAttributes(
        of snapshot: any XCUIElementSnapshot,
        includingValue: Bool
    ) -> RecordedAttributes {
        RecordedAttributes(
            identifier: nonEmpty(snapshot.identifier),
            label: nonEmpty(snapshot.label),
            value: includingValue ? snapshot.value as? String : nil,
            traits: traitTokens(
                elementType: snapshot.elementType,
                isEnabled: snapshot.isEnabled,
                isSelected: snapshot.isSelected
            ),
            frame: frameTuple(snapshot.frame)
        )
    }

    /// Resolve a root-relative index path back to an `XCUIElement` by descending direct children —
    /// the inverse of the position path `flattenSnapshot` records over `app.snapshot()`.
    private func element(at path: PositionPath, from root: XCUIApplication) -> XCUIElement {
        path.reduce(root as XCUIElement) { parent, index in
            parent.children(matching: .any).element(boundBy: index)
        }
    }

    /// An absolute screen point as an `XCUICoordinate` (offset from the app's origin).
    internal func coordinate(_ pointX: Double, _ pointY: Double) -> XCUICoordinate {
        self.app.coordinate(withNormalizedOffset: CGVector.zero)
            .withOffset(CGVector(dx: pointX, dy: pointY))
    }
}

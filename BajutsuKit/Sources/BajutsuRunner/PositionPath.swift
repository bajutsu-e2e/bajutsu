import Foundation

/// A root-relative path of child indices identifying one node in the element tree.
///
/// `[2, 0]` is the root's 3rd child's 1st child. BE-0105 stores this in an element's opaque
/// `backingElement` so a later tap re-derives *that one* element from a single query, rather than
/// re-walking the whole tree or re-resolving a predicate that could match a different element.
public typealias PositionPath = [Int]

/// Flatten a snapshot tree into the normalized `ElementSnapshot` list in pre-order.
///
/// The root is excluded — matching BE-0019's `descendants(matching: .any)` shape so the `/elements`
/// contract is unchanged. Each element carries a `PositionPathBacking` with its root-relative index path and the
/// attributes recorded here, so a later tap re-derives exactly this node and verifies it.
///
/// - Parameters:
///   - root: the tree to flatten.
///   - elementRoot: recorded on every backing, so actuation re-derives the path against the same
///     application handle the tree was read from (BE-0396).
///   - prune: a node this answers `true` for contributes neither itself nor its descendants. It
///     drops a subtree one root reports that another root reports in full, without disturbing the
///     paths of anything else: a pruned child still consumes its own index, so its siblings keep
///     theirs.
/// - Returns: every descendant of `root`, in pre-order.
public func flattenSnapshot(
    root: SnapshotNode,
    in elementRoot: ElementRoot = .app,
    prune: (SnapshotNode) -> Bool = { _ in false }
) -> [ElementSnapshot] {
    var found: [(path: PositionPath, recorded: RecordedAttributes)] = []
    func appendDescendants(of node: SnapshotNode, at path: PositionPath) {
        for (index, child) in node.nodeChildren.enumerated() where !prune(child) {
            let childPath: [Int] = path + [index]
            let recorded = RecordedAttributes(
                identifier: child.nodeIdentifier,
                label: child.nodeLabel,
                value: child.nodeValue,
                traits: child.nodeTraits,
                frame: child.nodeFrame
            )
            found.append((childPath, recorded))
            appendDescendants(of: child, at: childPath)
        }
    }
    appendDescendants(of: root, at: [])
    // Grouped by identity so the twin check stays linear on a screen with thousands of elements.
    let byIdentity: [IdentityKey: [RecordedAttributes]] = Dictionary(
        grouping: found.map(\.recorded),
        by: IdentityKey.init
    )
    return found.map { entry in
        let recorded: RecordedAttributes = entry.recorded
        let hasTwin: Bool = (byIdentity[IdentityKey(recorded)] ?? []).contains { other in
            isDistinctTwin(recorded, other)
        }
        return ElementSnapshot(
            identifier: recorded.identifier,
            label: recorded.label,
            value: recorded.value,
            traits: recorded.traits,
            frame: recorded.frame,
            backingElement: PositionPathBacking(
                path: entry.path,
                recorded: recorded,
                root: elementRoot,
                hasDistinctTwin: hasTwin
            )
        )
    }
}

/// Whether *other* shares *recorded*'s identity yet is a different control: it differs in value or frame,
/// the same split `resolvableMatchingIndex` draws between a duplicate registration and two controls.
///
/// Frames compare exactly, unlike `framesEqual`: both come out of one atomic snapshot, so there is no
/// settling gap to forgive, and a point of slack would leave the fallback on for two nearby controls.
private func isDistinctTwin(_ recorded: RecordedAttributes, _ other: RecordedAttributes) -> Bool {
    let lhs: ElementFrame = recorded.frame
    let rhs: ElementFrame = other.frame
    let sameFrame: Bool = lhs.x == rhs.x && lhs.y == rhs.y && lhs.width == rhs.width && lhs.height == rhs.height
    return attributesMatch(recorded: recorded, current: other)
        && !(recorded.value == other.value && sameFrame)
}

/// Whether a re-derived element still matches what was recorded at snapshot time.
///
/// Identity is identifier / label / traits: all three must be equal, or the position path now points
/// at a different element and the caller must return `stale` rather than act on it. Frame is
/// deliberately excluded. It once guarded against a sibling reordered into the same slot, but a
/// snapshot is taken while the UI may still be settling (a screen transition animating, a keyboard
/// pushing content up), so the same element legitimately moves between the snapshot and the tap — a
/// 49pt vertical shift of an unchanged field was read as stale on-device (BE-0287). The position
/// path plus identifier / label / traits already distinguishes a genuinely different element, so
/// matching on frame only turned a still-valid element into a false stale.
public func attributesMatch(
    recorded: RecordedAttributes,
    current: RecordedAttributes
) -> Bool {
    recorded.identifier == current.identifier
        && recorded.label == current.label
        && recorded.traits == current.traits
}

/// Return the index of the sole candidate with the recorded identity.
///
/// Zero matches and multiple matches both return nil: neither case identifies one element safely.
/// Callers can then use a stronger discriminator, such as the recorded position path, or report the
/// element as stale rather than choosing an arbitrary match.
///
/// No production path calls this today — `uniquelyIdentifiedElement` resolves through
/// `resolvableMatchingIndex` below, which subsumes the zero- and one-match answers and additionally
/// collapses a duplicate registration. Prefer that one unless strict uniqueness is the actual
/// question: resolving a fresh site through this function reintroduces the `stale` that a
/// `UIAlertController` button's double registration causes.
public func uniqueMatchingIndex(
    recorded: RecordedAttributes,
    candidates: [RecordedAttributes]
) -> Int? {
    var match: Int?
    for (index, candidate) in candidates.enumerated()
    where attributesMatch(recorded: recorded, current: candidate) {
        guard match == nil else {
            return nil
        }
        match = index
    }
    return match
}

/// Return the index to act on, treating several matches that agree on value and frame as one control.
///
/// `uniqueMatchingIndex` above refuses several matches because identity alone cannot tell two
/// different controls apart. A duplicate *registration* is not two controls: XCUITest reports a
/// standard `UIAlertController` button twice, at one frame, and refusing that pair leaves a button
/// plainly on screen unreachable — the position path cannot replay through an alert's live wrapper
/// nodes either, so the flat query is its only route. Matches that also agree on value and frame
/// therefore resolve to the first of them; any disagreement still returns nil, since two controls
/// reporting different content are the ambiguity a selector must fail on rather than guess at.
///
/// This is the runner-side twin of the host's `_collapse_identical_duplicates`
/// (`bajutsu/common/drivers/base/_functions.py`), which collapses the same artifact in an `/elements` reply, and the two
/// deliberately key on the same fields — identifier, label, traits, value, frame. Keep them in step:
/// this path is reached by `liveElement(for:)` re-resolving a *recorded* handle at actuation time, a
/// candidate set no `/elements` reply gated, so a field the host treats as distinguishing has to
/// distinguish here too or the runner guesses where the host fails loudly. In step on the *fields*,
/// though, never on the comparison: the host keys on the exact frame tuple because its frames come
/// out of one atomic `app.snapshot()`, while `framesEqual` below allows a point of slack because each
/// candidate's frame here is its own live fetch. Sync a field, never that tolerance.
///
/// Value and frame decide here even though `attributesMatch` ignores both, and the two are consistent:
/// that function compares what was *recorded* against what is *live now*, across a gap in which a
/// settling screen legitimately moves an element (BE-0287) and a slider's value legitimately changes,
/// while these candidates are all read from one live query and compared only against one another.
public func resolvableMatchingIndex(
    recorded: RecordedAttributes,
    candidates: [RecordedAttributes]
) -> Int? {
    let matched: [EnumeratedSequence<[RecordedAttributes]>.Element] = candidates.enumerated().filter { candidate in
        attributesMatch(recorded: recorded, current: candidate.element)
    }
    guard let first = matched.first else {
        return nil
    }
    guard
        matched.allSatisfy({ candidate in
            matched.allSatisfy { other in
                candidate.element.value == other.element.value
                    && framesEqual(candidate.element.frame, other.element.frame)
            }
        })
    else { return nil }
    return first.offset
}

/// Whether two recorded frames describe one place on screen, within a point.
///
/// Not exact equality, because the two sides are not read at one instant: `uniquelyIdentifiedElement`
/// maps `recordedAttributes(of:includingValue:)` over its candidates, and each candidate's `frame` is
/// its own XCUITest attribute fetch, so a still-settling screen (BE-0287 measured a 49pt shift) can report
/// one control's two registrations a fraction of a point apart. A point of slack keeps the group rule
/// from collapsing back into the stale failure it exists to remove, while two controls standing at two
/// places on screen stay a decisive point apart. The caller compares every match against every other
/// rather than against one anchor, so the spread across a group of three or more is held to a point
/// too, and the verdict does not depend on the order `allElementsBoundByIndex` happened to return.
private func framesEqual(_ lhs: ElementFrame, _ rhs: ElementFrame) -> Bool {
    abs(lhs.x - rhs.x) <= 1 && abs(lhs.y - rhs.y) <= 1
        && abs(lhs.width - rhs.width) <= 1 && abs(lhs.height - rhs.height) <= 1
}

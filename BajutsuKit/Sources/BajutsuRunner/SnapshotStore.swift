import Foundation

/// Manages content-addressed opaque handles for elements.
///
/// A handle is derived from the element's identity (identifier, label, traits),
/// not from a per-snapshot generation counter, so an element that is still on
/// screen keeps the same handle across snapshots. A redundant `/elements` read —
/// one the Python driver's transport-retry seam re-sends — therefore re-issues
/// the identical handle rather than stranding it, which is the failure class
/// this addresses (BE-0312). A handle goes stale only when the element it names
/// leaves the screen or changes identity; a handle string that was never issued
/// is not-found. `value` and `frame` are excluded from the derivation on purpose:
/// a screen settling after a transition re-snapshots repeatedly, and a `frame`
/// that shifts or a `value` that ticks (a loading label, a countdown, a spinner)
/// between two interleaved reads would give one unchanged element two handles and
/// reopen the race — and neither buys actuation precision, since the runner acts
/// through the resolved `backingElement`. This is the same identity
/// `PositionPath.attributesMatch` uses (BE-0287). The `h-` prefix is kept as an
/// opaque-handle namespace; only what follows it changes from a generation-index
/// to an identity encoding.
internal final class SnapshotStore {
    internal enum LookupResult {
        case found(ElementSnapshot)
        case notFound
        case stale
    }

    // The HTTP server handles connections concurrently (BE-0287), so /elements
    // and /tap can reach the store at the same time; guard the mutable state.
    private let lock = NSLock()
    private var currentElements: [String: ElementSnapshot] = [:]
    // Every handle ever issued, so a handle whose element has left the screen
    // reads as `.stale` (once issued, now gone) rather than `.notFound`. Grows
    // for the runner process's lifetime (bounded by distinct elements ever seen);
    // a per-run bound can be added later if a measurement shows it matters.
    private var everIssuedHandles: Set<String> = []

    /// Derive a stable handle from the element's identity.
    ///
    /// `backingElement`, `value`, and `frame` are excluded on purpose (see the type
    /// comment): the reference changes every query, and the value and frame change
    /// while a screen settles.
    private func contentHandle(for snapshot: ElementSnapshot) -> String {
        var hasher = Hasher()
        hasher.combine(snapshot.identifier)
        hasher.combine(snapshot.label)
        hasher.combine(snapshot.traits)
        return "h-\(hasher.finalize())"
    }

    internal func refreshSnapshot(elements: [ElementSnapshot]) -> [(handle: String, snapshot: ElementSnapshot)] {
        self.lock.withLock {
            self.currentElements.removeAll()
            // Two identity-identical elements in one snapshot (say, two buttons both
            // labeled "Delete" with no identifier) would collide on the same content
            // handle; break the tie by query-order occurrence so each keeps a distinct
            // handle. The stored `backingElement` is always this query's fresh reference.
            var occurrence: [String: Int] = [:]
            return elements.map { snapshot in
                let base: String = self.contentHandle(for: snapshot)
                let seen: Int = occurrence[base, default: 0]
                occurrence[base] = seen + 1
                let handle: String = seen == 0 ? base : "\(base)-\(seen)"
                self.currentElements[handle] = snapshot
                self.everIssuedHandles.insert(handle)
                return (handle, snapshot)
            }
        }
    }

    internal func lookup(handle: String) -> LookupResult {
        self.lock.withLock {
            if let snapshot = self.currentElements[handle] {
                return .found(snapshot)
            }
            return self.everIssuedHandles.contains(handle) ? .stale : .notFound
        }
    }

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}

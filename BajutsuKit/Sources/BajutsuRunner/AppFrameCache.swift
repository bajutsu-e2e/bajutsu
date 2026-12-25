import Foundation

/// The app window's frame, in points, read once and then served from memory (BE-0407 Unit 7).
///
/// An app can rotate itself, which moves the window with nothing to tell the runner, and a frame
/// read before or during the turn stays behind. So the frame is dropped once the app's UI turns
/// between portrait and landscape, and the cache is not trusted to refuse a point: `contains` reads
/// the window again first, for a frame read mid-turn. `.zero`, which `app.frame` answers while the
/// app is not in front, is never kept, or it would refuse every later tap.
///
/// A class, so no exclusive access to the cache is held while *read* runs: an XCTest query can spin
/// the run loop, and whatever runs on it may ask for the frame too.
public final class AppFrameCache {
    private enum Facing {
        case landscape
        case portrait
    }

    private var cached: CGRect?
    private var faced: Facing?

    /// An empty cache, so the first read is live.
    public init() {
        self.cached = nil
        self.faced = nil
    }

    /// The cached frame, or else a live one from *read*, kept unless it is `.zero`.
    public func frame(read: () -> CGRect) -> CGRect {
        if let cached = self.cached {
            return cached
        }
        let live: CGRect = read()
        if live != .zero {
            self.cached = live
        }
        return live
    }

    /// Whether *point* lies in the window, reading a cached frame again before answering no.
    public func contains(_ point: CGPoint, read: () -> CGRect) -> Bool {
        let wasCached: Bool = self.cached != nil
        if self.frame(read: read).contains(point) {
            return true
        }
        guard wasCached else {
            return false
        }
        self.invalidate()
        return self.frame(read: read).contains(point)
    }

    /// Drops the frame, so the next read is live.
    public func invalidate() {
        self.cached = nil
    }

    /// Drops the frame when *landscape*, the way the app's UI faces now, differs from the last call.
    ///
    /// Call it before every read. The frame's own shape says nothing: in iPad Split View a window is
    /// portrait-shaped on a landscape screen.
    public func invalidateIfTurned(landscape: Bool) {
        let facing: Facing = landscape ? .landscape : .portrait
        if let faced = self.faced, faced != facing {
            self.invalidate()
        }
        self.faced = facing
    }

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}

import Foundation

/// The app window's frame, in points, read once and then served from memory (BE-0407 Unit 7).
///
/// An app can rotate itself, which moves the window with nothing to tell the runner, and a frame
/// read before or during the turn stays behind. So a frame of the wrong shape for the app's
/// orientation is dropped, and the cache is not trusted to refuse a point: `contains` reads the
/// window again first, for the turn a shape cannot show. `.zero`, which `app.frame` answers while the
/// app is not in front, is never kept, or it would refuse every later tap.
///
/// A class, so no exclusive access to the cache is held while *read* runs: an XCTest query can spin
/// the run loop, and whatever runs on it may ask for the frame too.
public final class AppFrameCache {
    private var cached: CGRect?

    /// An empty cache, so the first read is live.
    public init() {
        self.cached = nil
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

    /// Drops a frame shaped for the other way up than *landscape*, the way the app's UI faces now.
    public func invalidate(disagreeingWithLandscape landscape: Bool) {
        if let cached = self.cached, (cached.width > cached.height) != landscape {
            self.invalidate()
        }
    }

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}

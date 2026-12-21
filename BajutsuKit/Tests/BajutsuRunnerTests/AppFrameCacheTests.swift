import Foundation
import XCTest

@testable import BajutsuRunner

/// The window-frame cache behind a tap's reachability test, across an app that rotates itself.
internal final class AppFrameCacheTests: XCTestCase {
    private let portrait: CGRect = .init(x: 0, y: 0, width: 400, height: 800)
    private let landscape: CGRect = .init(x: 0, y: 0, width: 800, height: 400)
    // Inside `landscape` only.
    private let farRight: CGPoint = .init(x: 700, y: 200)

    internal func testServesTheFirstFrameFromMemory() {
        let cache: AppFrameCache = .init()
        XCTAssertEqual(cache.frame { self.portrait }, self.portrait)
        XCTAssertEqual(cache.frame { self.landscape }, self.portrait)
    }

    internal func testNeverKeepsAZeroFrame() {
        let cache: AppFrameCache = .init()
        XCTAssertEqual(cache.frame { .zero }, .zero)
        XCTAssertEqual(cache.frame { self.portrait }, self.portrait)
    }

    internal func testReadsLiveAfterInvalidate() {
        let cache: AppFrameCache = .init()
        _ = cache.frame { self.portrait }
        cache.invalidate()
        XCTAssertEqual(cache.frame { self.landscape }, self.landscape)
    }

    internal func testDropsTheFrameWhenTheUITurns() {
        let cache: AppFrameCache = .init()
        cache.invalidateIfTurned(landscape: false)
        _ = cache.frame { self.portrait }
        cache.invalidateIfTurned(landscape: true)
        XCTAssertEqual(cache.frame { self.landscape }, self.landscape)
    }

    // An iPad Split View window is portrait-shaped on a landscape screen.
    internal func testKeepsTheFrameWhileTheUIFacesTheSameWay() {
        let cache: AppFrameCache = .init()
        cache.invalidateIfTurned(landscape: true)
        _ = cache.frame { self.portrait }
        cache.invalidateIfTurned(landscape: true)
        XCTAssertEqual(cache.frame { self.landscape }, self.portrait)
    }

    internal func testReadsAgainBeforeRefusingAPointOutsideAStaleFrame() {
        let cache: AppFrameCache = .init()
        _ = cache.frame { self.portrait }
        XCTAssertTrue(cache.contains(self.farRight) { self.landscape })
        XCTAssertEqual(cache.frame { self.portrait }, self.landscape)
    }

    internal func testAcceptsAPointInTheCachedFrameWithoutReading() {
        let cache: AppFrameCache = .init()
        _ = cache.frame { self.landscape }
        var reads: Int = 0
        XCTAssertTrue(
            cache.contains(self.farRight) {
                reads += 1
                return self.portrait
            }
        )
        XCTAssertEqual(reads, 0)
    }

    internal func testRefusesAPointOutsideTheLiveFrameAfterOneRead() {
        let cache: AppFrameCache = .init()
        var reads: Int = 0
        let read: () -> CGRect = {
            reads += 1
            return self.portrait
        }
        XCTAssertFalse(cache.contains(self.farRight, read: read))
        XCTAssertEqual(reads, 1)
        XCTAssertFalse(cache.contains(self.farRight, read: read))
        XCTAssertEqual(reads, 2)
    }

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}

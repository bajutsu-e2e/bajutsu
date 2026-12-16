import Foundation
import XCTest

@testable import BajutsuKit

/// Unit tests for the touch-marker model — the part of the touch visualization that is pure Foundation and
/// needs no Simulator (mirrors `BajutsuScreenTransitionStoreTests`).
///
/// The `UIWindow.sendEvent(_:)` hook and the `CALayer` drawing need a live UIKit app, so they are confirmed
/// on-device instead.
internal final class BajutsuTouchMarkerTests: XCTestCase {
    /// Stands in for a window or a layer: the rules compare identity alone.
    private final class Window: NSObject {
        deinit {
            // Nothing to release.
        }
    }

    private func point(_ horizontal: Double, _ vertical: Double) -> BajutsuTouchPoint {
        BajutsuTouchPoint(x: horizontal, y: vertical)
    }

    internal func testTapMarkSurvivesTheTouchLifting() {
        var model: BajutsuTouchModel<Int> = .init()
        model.apply(id: 1, phase: .began, at: self.point(10, 10))
        model.apply(id: 1, phase: .ended, at: self.point(10, 10))

        // The whole point of the design: nothing removes the mark when the touch ends, so the
        // step's screenshot still shows where the step touched.
        XCTAssertEqual(model.visibleMarks.count, 1)
        XCTAssertEqual(model.mark(for: 1)?.isActive, false)
        XCTAssertFalse(model.hasActiveTouch)
    }

    internal func testNextGestureClearsThePreviousMarks() {
        var model: BajutsuTouchModel<Int> = .init()
        model.apply(id: 1, phase: .began, at: self.point(10, 10))
        model.apply(id: 1, phase: .ended, at: self.point(10, 10))

        let cleared: [Int] = model.apply(id: 2, phase: .began, at: self.point(50, 50))

        XCTAssertEqual(cleared, [1])
        XCTAssertEqual(model.visibleMarks.map(\.id), [2])
    }

    internal func testSecondFingerDoesNotEraseTheFirst() {
        var model: BajutsuTouchModel<Int> = .init()
        model.apply(id: 1, phase: .began, at: self.point(10, 10))

        // A pinch's second contact begins while the first is still down, so it joins the gesture
        // in progress rather than starting a new one.
        let cleared: [Int] = model.apply(id: 2, phase: .began, at: self.point(90, 90))

        XCTAssertEqual(cleared, [])
        XCTAssertEqual(model.visibleMarks.map(\.id), [1, 2])
    }

    internal func testMovementIsRecordedAsATrail() {
        var model: BajutsuTouchModel<Int> = .init()
        model.apply(id: 1, phase: .began, at: self.point(0, 0))
        model.apply(id: 1, phase: .moved, at: self.point(0, 30))
        model.apply(id: 1, phase: .moved, at: self.point(0, 60))
        model.apply(id: 1, phase: .ended, at: self.point(0, 90))

        XCTAssertEqual(
            model.mark(for: 1)?.trail,
            [self.point(0, 0), self.point(0, 30), self.point(0, 60), self.point(0, 90)]
        )
        XCTAssertEqual(model.mark(for: 1)?.point, self.point(0, 90))
    }

    internal func testMovesCloserThanTheSpacingAreNotRecorded() {
        var model: BajutsuTouchModel<Int> = .init()
        model.apply(id: 1, phase: .began, at: self.point(0, 0))
        model.apply(id: 1, phase: .moved, at: self.point(0, 1))
        model.apply(id: 1, phase: .moved, at: self.point(0, 1.5))

        XCTAssertEqual(model.mark(for: 1)?.trail, [self.point(0, 0)])
        // The contact itself still tracks the finger even when the trail records nothing.
        XCTAssertEqual(model.mark(for: 1)?.point, self.point(0, 1.5))
    }

    internal func testTrailIsBounded() {
        var model: BajutsuTouchModel<Int> = .init()
        model.apply(id: 1, phase: .began, at: self.point(0, 0))
        for step in 1...(BajutsuTouchMarker.maximumTrailPoints + 50) {
            model.apply(id: 1, phase: .moved, at: self.point(0, Double(step) * 10))
        }

        XCTAssertEqual(model.mark(for: 1)?.trail.count, BajutsuTouchMarker.maximumTrailPoints)
    }

    internal func testStationaryTouchKeepsItsMarkInPlace() {
        var model: BajutsuTouchModel<Int> = .init()
        model.apply(id: 1, phase: .began, at: self.point(20, 20))
        model.apply(id: 1, phase: .stationary, at: self.point(20, 20))

        XCTAssertEqual(model.mark(for: 1)?.point, self.point(20, 20))
        XCTAssertTrue(model.hasActiveTouch)
    }

    internal func testEventsForAnUnknownTouchAreIgnored() {
        var model: BajutsuTouchModel<Int> = .init()
        model.apply(id: 1, phase: .moved, at: self.point(5, 5))
        model.apply(id: 1, phase: .ended, at: self.point(5, 5))

        XCTAssertTrue(model.visibleMarks.isEmpty)
    }

    internal func testATouchMissingFromTheEventIsEnded() {
        var model: BajutsuTouchModel<Int> = .init()
        model.apply(id: 1, phase: .began, at: self.point(0, 0))
        // The touch's `.ended` never arrives — a window torn down mid-gesture stops delivering
        // events. Without recovery `hasActiveTouch` would latch true and never clear again.
        model.endTouchesMissing(from: [])

        XCTAssertFalse(model.hasActiveTouch)
        XCTAssertEqual(model.visibleMarks.count, 1, "the mark stays visible; only its touch ended")
    }

    internal func testATouchStillInTheEventStaysActive() {
        var model: BajutsuTouchModel<Int> = .init()
        model.apply(id: 1, phase: .began, at: self.point(0, 0))
        model.apply(id: 2, phase: .began, at: self.point(9, 9))
        model.endTouchesMissing(from: [1, 2])

        XCTAssertTrue(model.hasActiveTouch)
    }

    internal func testAGestureClearsAgainAfterALostTouchEnd() {
        var model: BajutsuTouchModel<Int> = .init()
        model.apply(id: 1, phase: .began, at: self.point(0, 0))
        model.endTouchesMissing(from: [])

        XCTAssertEqual(model.apply(id: 2, phase: .began, at: self.point(5, 5)), [1])
    }

    internal func testClearAllReportsEverythingItRemoved() {
        var model: BajutsuTouchModel<Int> = .init()
        model.apply(id: 1, phase: .began, at: self.point(0, 0))
        model.apply(id: 2, phase: .began, at: self.point(1, 1))

        XCTAssertEqual(model.clearAll(), [1, 2])
        XCTAssertTrue(model.visibleMarks.isEmpty)
    }

    internal func testMarksOfATouchOnAnotherWindowGoToTheKeyWindow() {
        // A touch on the edit menu's own window must not add a layer there (iOS 27 then refuses the
        // menu's Paste as unconfirmed), so the mark is drawn in the scene's key window instead.
        let menuWindow: Window = .init()
        let keyWindow: Window = .init()

        let host: Window = BajutsuTouchMarker.hostWindow(touched: menuWindow, sceneKey: keyWindow)

        XCTAssertIdentical(host, keyWindow)
    }

    internal func testMarksFallBackToTheTouchedWindowWithoutAKeyWindow() {
        let touched: Window = .init()

        let host: Window = BajutsuTouchMarker.hostWindow(touched: touched, sceneKey: nil)

        XCTAssertIdentical(host, touched)
    }

    internal func testMarksMoveWhenALaterEventChoosesAnotherHost() {
        // A touch whose first event found no key window was drawn in the touched window, which can
        // be the edit menu's; once a key window appears the marks must leave it.
        let menuWindow: Window = .init()
        let keyWindow: Window = .init()

        XCTAssertTrue(BajutsuTouchMarker.needsReparenting(parent: menuWindow, host: keyWindow))
        XCTAssertFalse(BajutsuTouchMarker.needsReparenting(parent: keyWindow, host: keyWindow))
    }

    internal func testUnparentedMarksAreAddedToTheHost() {
        XCTAssertTrue(BajutsuTouchMarker.needsReparenting(parent: nil, host: Window()))
    }

    deinit {
        // XCTest requires no teardown of the instance itself.
    }
}

import Foundation
import XCTest

@testable import BajutsuRunner

/// The XCUITest-operation serialization guard: no two operations may run — or *re-enter* — at once.
///
/// `app.snapshot()` / `app.screenshot()` / an interaction pumps the main run loop while it waits on
/// the app, and that spin drains the main dispatch queue. The concurrent HTTP server can deliver a
/// second operation (a scenario `/elements` alongside an evidence `/screenshot`) whose
/// `DispatchQueue.main.sync` block the spin would then run *inside* the first — re-entrancy XCUITest
/// forbids, which aborts the XCTest host (the CI-only mid-run crash). `Router.actuationLock` serializes
/// on the connection side so the second operation never enqueues onto main while the first is in
/// flight. This exercises that off the main thread (the connection path the direct-call RouterTests
/// never reach), with a provider that spins the run loop on entry so a missing lock *would* re-enter.
internal final class RouterConcurrencyTests: XCTestCase {
    /// A provider whose read spins the main run loop on entry, recording the peak overlap.
    ///
    /// Run through the Router's off-main path, a second concurrent read re-enters here iff nothing
    /// serializes them.
    private final class ReentrancyProbe: ElementProviding {
        private(set) var maxConcurrent: Int = 0
        private var current: Int = 0  // main-thread-confined: every call runs on main via the Router
        let spin: TimeInterval

        init(spin: TimeInterval) { self.spin = spin }

        func queryElements() -> [ElementSnapshot] {
            self.current += 1
            self.maxConcurrent = Swift.max(self.maxConcurrent, self.current)
            // Pump the main run loop the way a real `app.snapshot()` does; without the lock, a second
            // handler's queued main block is drained here and re-enters this method (current == 2).
            RunLoop.current.run(until: Date(timeIntervalSinceNow: self.spin))
            self.current -= 1
            return []
        }

        func tap(backingElement _: AnyObject, taps _: Int, duration _: TimeInterval) -> TapResult { .ok }
        func isHittable(backingElement _: AnyObject) -> TapResult { .ok }
        func tapPoint(x _: Double, y _: Double) -> TapResult { .ok }
        func gesture(backingElement _: AnyObject, kind _: String, scale _: Double, radians _: Double) -> TapResult {
            .ok
        }
        func swipe(fromX _: Double, fromY _: Double, toX _: Double, toY _: Double) -> TapResult { .ok }
        func scroll(fromX _: Double, fromY _: Double, toX _: Double, toY _: Double) -> TapResult { .ok }
        func screenSize() -> (width: Double, height: Double) { (390, 844) }
        func typeText(_: String) -> TapResult { .ok }
        func deleteText(count _: Int) -> TapResult { .ok }
        func pressKey(_: String, count _: Int) -> TapResult { .ok }
        func setPickerValue(backingElement _: AnyObject, value _: String) -> TapResult { .ok }
        func querySystemAlertButtons() -> [ElementSnapshot] { [] }
        func tapSystemAlertButton(backingElement _: AnyObject) -> TapResult { .ok }
        func queryNotificationBanner() -> [ElementSnapshot] { [] }
        func screenshot() -> Data? { nil }
        func renderGrid(cellPoints _: Int) -> RenderGridCapture? { nil }
        func enterApp(bundleId _: String) -> AppActivationResult { .ok }
        func leaveApp() -> AppActivationResult { .ok }
        func targetApp(bundleId _: String) {
            // Nothing to record: these tests never retarget.
        }
        func openUrl(_: String) -> AppOpenResult { .ok }
        func setLocation(lat _: Double, lon _: Double) -> LocationResult { .ok }
        func clearLocation() -> LocationResult { .ok }
        func setOrientation(_: DeviceOrientationName) -> OrientationResult {
            self.readOrientation()
        }
        func readOrientation() -> OrientationResult {
            .ok(orientation: "portrait", width: 390, height: 844, foldable: false)
        }
        func setPosture(angle: Double) -> PostureResult { .ok(angle: angle) }
        func readPosture() -> PostureResult { .ok(angle: 0) }
        func setPostureHID(angle: Double) -> PostureResult { .ok(angle: angle) }
        func readPostureHID() -> PostureResult { .ok(angle: 0) }
        func appState() -> AppRunState { .runningForeground }

        deinit {
            // Declared for `required_deinit`; there is nothing to release by hand.
        }
    }

    internal func testConcurrentReadsAreSerializedNotReentrant() {
        let probe: RouterConcurrencyTests.ReentrancyProbe = ReentrancyProbe(spin: 0.2)
        let router = Router(provider: probe)
        let both = XCTestExpectation(description: "both reads returned")
        both.expectedFulfillmentCount = 2

        // Two concurrent `/elements` off the main thread — the connection-handler path. Both dispatch
        // their XCUITest work onto main; `wait(for:)` below pumps the main run loop that services them.
        for _ in 0..<2 {
            DispatchQueue.global().async {
                _ = router.handle(HTTPRequest(method: "GET", path: "/elements", body: nil))
                both.fulfill()
            }
        }
        self.wait(for: [both], timeout: 5)

        // Serialized: the second read waited on `actuationLock` and never re-entered the first's
        // run-loop spin. Without the lock this is 2 (the second block drained mid-first-snapshot).
        XCTAssertEqual(probe.maxConcurrent, 1, "XCUITest operations must never run or re-enter concurrently")
    }

    internal func testHealthIsAnswerableWhileAReadHoldsTheLock() {
        // The lock must not wedge the server: `/health` touches no XCUITest state, takes no lock, and
        // must answer while a read holds it — the "runner busy, not dead" signal the driver relies on.
        let probe: RouterConcurrencyTests.ReentrancyProbe = ReentrancyProbe(spin: 0.3)
        let router = Router(provider: probe)
        let readReturned = XCTestExpectation(description: "read returned")
        DispatchQueue.global().async {
            _ = router.handle(HTTPRequest(method: "GET", path: "/elements", body: nil))
            readReturned.fulfill()
        }
        // `/health` never routes through `onMain`, so it returns on the calling thread regardless of
        // the lock — a direct call answers immediately even as the read above holds it.
        let health: HTTPResponse = router.handle(HTTPRequest(method: "GET", path: "/health", body: nil))
        let json: JSONObject? = try? JSONSerialization.jsonObject(with: health.body) as? JSONObject
        XCTAssertEqual(json?["status"] as? String, "ready")
        self.wait(for: [readReturned], timeout: 5)
    }

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}

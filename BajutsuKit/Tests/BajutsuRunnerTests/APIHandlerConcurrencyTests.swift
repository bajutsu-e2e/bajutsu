import Foundation
import XCTest

@testable import BajutsuRunner

/// The XCUITest-operation serialization guard, on the stack Unit 4 makes the production path (BE-0381).
///
/// `APIHandler.operations` is what carries BE-0323 now — no two XCUITest operations may run, or
/// *re-enter*, at once — and this suite is what would keep guarding it if `Router` and
/// `RouterConcurrencyTests` were deleted together.
///
/// The regression it has to catch is an operation that stops routing through the queue, not someone
/// typing `attributes: .concurrent`. So each case holds one operation on the main thread and then
/// dispatches a probe onto the queue: while the operation is in flight the probe must not run, which
/// is true only if the operation is *occupying* the queue. An operation that called the provider
/// inline, or took its own queue, leaves the probe free to run and fails the assertion — and so does
/// making the queue concurrent, since the probe would then run alongside the held operation.
///
/// A provider-side overlap counter cannot do this job, which is why the assertion lives here rather
/// than in a live-server test. Measured on this stack: with the queue made `attributes: .concurrent`,
/// two `/elements` over the socket really do run concurrently on it — queue peak 2 — while a probe
/// counting its own overlap inside the provider still reports 1, because libdispatch does not run a
/// second main-queue block while the first is executing (a marker dispatched during a
/// `RunLoop.run(until:)` spin inside a main block does not run; the same marker outside one does).
/// That is also why BE-0323's abort only ever appeared under XCUITest's own run loop, and why
/// `RouterConcurrencyTests`' counterpart assertion passes with `Router.actuationLock` removed
/// outright.
///
/// A listener swap is the one change these assertions are blind to: they would have to be re-pointed
/// at whatever serializes there.
internal final class APIHandlerConcurrencyTests: XCTestCase {
    /// A provider that parks the operation on the main thread until the test releases it, standing in for the run-loop
    /// spin a real `app.snapshot()` or interaction performs while it waits on the app.
    private final class HoldingProvider: ElementProviding {
        let entered = DispatchSemaphore(value: 0)
        let release = DispatchSemaphore(value: 0)

        private func hold() {
            self.entered.signal()
            // Bounded: this runs on the main thread inside `APIHandler.serialized`'s
            // `DispatchQueue.main.sync`, so an unbounded wait would stop the run loop the test's own
            // `wait(for:)` needs to time out — a hang with no diagnostic instead of a failure.
            _ = self.release.wait(timeout: .now() + 10)
        }

        func queryElements() -> [ElementSnapshot] {
            self.hold()
            return []
        }

        func tapPoint(x _: Double, y _: Double) -> TapResult {
            self.hold()
            return .ok
        }

        func typeText(_: String) -> TapResult {
            self.hold()
            return .ok
        }

        func tap(backingElement _: AnyObject, taps _: Int, duration _: TimeInterval) -> TapResult { .ok }
        func isHittable(backingElement _: AnyObject) -> TapResult { .ok }
        func gesture(backingElement _: AnyObject, kind _: String, scale _: Double, radians _: Double) -> TapResult {
            .ok
        }
        func swipe(fromX _: Double, fromY _: Double, toX _: Double, toY _: Double) -> TapResult { .ok }
        func scroll(fromX _: Double, fromY _: Double, toX _: Double, toY _: Double) -> TapResult { .ok }
        func screenSize() -> (width: Double, height: Double) { (390, 844) }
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
            // Nothing to hold: the probe never retargets.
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

    internal func testAReadOccupiesTheQueue() {
        self.assertOccupiesTheQueue("/elements") { handler in
            _ = try await handler.queryElements(.init())
        }
    }

    internal func testAnActuationOccupiesTheQueue() {
        self.assertOccupiesTheQueue("/tap") { handler in
            _ = try await handler.tap(.init(body: .json(.init(point: [12, 34]))))
        }
    }

    internal func testATextEditOccupiesTheQueue() {
        self.assertOccupiesTheQueue("/type") { handler in
            _ = try await handler.typeText(.init(body: .json(.init(text: "hello"))))
        }
    }

    // MARK: - Helper

    /// Runs *operation*, and while it is parked on the main thread checks that a block dispatched onto `operations`
    /// cannot run — then that it runs once the operation returns, so a probe that never ran for an unrelated reason
    /// cannot pass this by accident.
    private func assertOccupiesTheQueue(
        _ name: String,
        _ operation: @escaping @Sendable (APIHandler) async throws -> Void
    ) {
        let provider: HoldingProvider = .init()
        let handler = APIHandler(provider: provider)
        let probeRan = DispatchSemaphore(value: 0)
        let probed = XCTestExpectation(description: "probe dispatched during \(name)")
        let returned = XCTestExpectation(description: "\(name) returned")
        // `@unchecked Sendable` box: written on the probing thread before `probed` is fulfilled, read
        // on main after `wait(for:)` returns.
        final class Observed: @unchecked Sendable {
            var ranWhileHeld: Bool = true

            deinit {
                // Declared for `required_deinit`; there is nothing to release by hand.
            }
        }
        let observed = Observed()

        // Off the main thread throughout: the main thread's job is to spin the run loop that services
        // the operation's `DispatchQueue.main.sync`, exactly as the live-server tests do.
        DispatchQueue.global().async {
            // Bounded off-main too: a missed signal should fail the assertion below rather than leave
            // this thread blocked for the rest of the run.
            _ = provider.entered.wait(timeout: .now() + 10)
            handler.operations.async { probeRan.signal() }
            // Bounded: a queue the held operation occupies cannot run this, so the wait is expected to
            // time out. A bypassed or concurrent queue runs it immediately.
            observed.ranWhileHeld = probeRan.wait(timeout: .now() + 0.3) == .success
            probed.fulfill()
            provider.release.signal()
        }
        Task(priority: .userInitiated) {
            try? await operation(handler)
            returned.fulfill()
        }
        self.wait(for: [probed, returned], timeout: 10)

        XCTAssertFalse(
            observed.ranWhileHeld,
            "\(name) must hold `operations` for the whole operation (BE-0323)"
        )
        // Only meaningful when the probe was still pending: a probe that already ran above consumed
        // this signal, and re-checking it would report a second, misleading failure.
        if !observed.ranWhileHeld {
            XCTAssertEqual(
                probeRan.wait(timeout: .now() + 5),
                .success,
                "the probe must run once \(name) releases the queue"
            )
        }
    }

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}

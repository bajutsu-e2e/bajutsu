import Foundation
import XCTest
import BajutsuRunner

/// Why the runner cannot deliver taps the way `BAJUTSU_TAP_SYNTHESIS` asked. The runner refuses to
/// serve on it (`RunnerUITest`) rather than fall back to another mode.
struct TapSynthesisUnavailable: Error, CustomStringConvertible {
    let mode: TapSynthesisMode
    let reason: String
    var description: String { "tapSynthesis \(mode.rawValue) is unavailable: \(reason)" }
}

/// Builds the one synthesizer the runner uses for its whole life.
///
/// `inApp`'s channel is only checked here for its configuration; whether the app answers is known
/// only once it has launched, which `InAppTapSynthesizer.awaitApp` checks before the runner serves.
///
/// Throws: `TapSynthesisUnavailable`, naming what is missing.
func makeTapSynthesizer(
    mode: TapSynthesisMode, app: @escaping () -> XCUIApplication,
    screenSize: @escaping () -> (width: Double, height: Double), launchEnvironment: [String: String]
) throws -> TapSynthesizing {
    func unavailable(_ reason: String) -> TapSynthesisUnavailable {
        TapSynthesisUnavailable(mode: mode, reason: reason)
    }
    // Every mode but `public` taps a handle at XCUITest's own hit point and reads the executor's
    // lean tree, so those two are required alongside the mode's own route.
    if mode != .public {
        if let reason = BJPrivateXCTest.hitPointUnavailableReason() { throw unavailable(reason) }
        if let reason = BJPrivateXCTest.leanSnapshotUnavailableReason() { throw unavailable(reason) }
    }
    switch mode {
    case .public:
        return PublicTapSynthesizer(app: app)
    case .eventPath:
        if let reason = BJPrivateXCTest.eventPathUnavailableReason() { throw unavailable(reason) }
        return EventPathTapSynthesizer(app: app)
    case .hid:
        do {
            return HIDTapSynthesizer(touch: try SimulatorHIDTouch.make(), app: app, screenSize: screenSize)
        } catch let failure as SimulatorHIDTouch.Unavailable {
            throw unavailable(failure.description)
        }
    case .inApp:
        do {
            return InAppTapSynthesizer(client: try InAppTapClient(launchEnvironment: launchEnvironment))
        } catch let failure as InAppTapClient.Unavailable {
            throw unavailable(failure.description)
        }
    }
}

/// `XCUICoordinate.tap()`: today's behavior, XCUITest's waits included.
final class PublicTapSynthesizer: TapSynthesizing {
    let mode = TapSynthesisMode.public
    private let app: () -> XCUIApplication

    init(app: @escaping () -> XCUIApplication) { self.app = app }

    func tap(x: Double, y: Double) -> TapResult {
        let point = app().coordinate(withNormalizedOffset: CGVector(dx: 0, dy: 0))
            .withOffset(CGVector(dx: x, dy: y))
        SynthesisLedger.shared.mark { point.tap() }
        return .ok
    }

    func drain() {}
}

/// A raw touch record handed to the daemon's event synthesizer, answered as soon as it is handed
/// over. Measured on an iPhone 17 Pro Simulator (BE-0409), ~195 ms of every XCUITest tap is the
/// daemon waiting after delivery before it confirms; this route leaves that wait to the next touch,
/// which drains it first, so two touches never overlap.
///
/// It skips what `XCUICoordinate.tap()` does before it synthesizes: waiting for the app to go
/// idle, and handing an interrupting system alert to the interruption monitor.
final class EventPathTapSynthesizer: TapSynthesizing {
    let mode = TapSynthesisMode.eventPath
    private let app: () -> XCUIApplication

    /// The touch in flight, if any. Touched on the main thread and from the daemon's reply, so it is
    /// guarded.
    private let lock = NSLock()
    private var pending = false
    private var failure: String?

    /// How long a drain waits for the daemon to confirm. A confirmation that never comes is reported
    /// and the next touch goes ahead, since nothing else would ever end the wait.
    private static let confirmationTimeout: TimeInterval = 5

    init(app: @escaping () -> XCUIApplication) { self.app = app }

    func tap(x: Double, y: Double) -> TapResult {
        drain()
        let orientation = BJPrivateXCTest.interfaceOrientation(of: app())
        let ledger = SynthesisLedger.shared
        // The window stays open until the daemon confirms, so a drop logged in between is judged
        // against this touch (BE-0462).
        let window = ledger.open()
        lock.lock()
        pending = true
        lock.unlock()
        let handed = BJPrivateXCTest.synthesizeTap(at: CGPoint(x: x, y: y), orientation: orientation) { [weak self] delivered, failure in
            ledger.close(window)
            guard let self else { return }
            self.lock.lock()
            self.pending = false
            if !delivered { self.failure = failure ?? "no reason given" }
            self.lock.unlock()
        }
        guard handed else {
            lock.lock()
            pending = false
            lock.unlock()
            ledger.close(window)
            Self.log("the daemon's event synthesizer did not take the touch at (\(x), \(y))")
            return .stale
        }
        return .ok
    }

    func drain() {
        let deadline = Date().addingTimeInterval(Self.confirmationTimeout)
        while true {
            lock.lock()
            let waiting = pending
            let failed = failure
            failure = nil
            lock.unlock()
            // The earlier request already answered `ok`; its refusal can only be reported here.
            if let failed { Self.log("the daemon refused the previous touch: \(failed)") }
            guard waiting else { return }
            guard Date() < deadline else {
                Self.log("the daemon never confirmed the previous touch within \(Int(Self.confirmationTimeout))s")
                lock.lock()
                pending = false
                lock.unlock()
                return
            }
            // The reply may be delivered on the main run loop, which this thread may be holding.
            if Thread.isMainThread {
                RunLoop.current.run(mode: .default, before: Date(timeIntervalSinceNow: 0.002))
            } else {
                Thread.sleep(forTimeInterval: 0.002)
            }
        }
    }

    private static func log(_ message: String) {
        FileHandle.standardError.write(Data("bajutsu runner: eventPath: \(message)\n".utf8))
    }
}

/// Digitizer events from the runner into the Simulator's HID event system.
///
/// The event system confirms nothing, so this route cannot vouch for a touch's delivery: it marks
/// no ledger window, its replies carry no `synthesisId`, and the host does not judge them for a
/// drop (BE-0462). It skips XCUITest's idle wait and interruption handling as `eventPath` does.
final class HIDTapSynthesizer: TapSynthesizing {
    let mode = TapSynthesisMode.hid
    private let touch: SimulatorHIDTouch
    private let app: () -> XCUIApplication
    private let screenSize: () -> (width: Double, height: Double)

    /// *screenSize* is the app window's size in points, which the provider already caches.
    init(
        touch: SimulatorHIDTouch, app: @escaping () -> XCUIApplication,
        screenSize: @escaping () -> (width: Double, height: Double)
    ) {
        self.touch = touch
        self.app = app
        self.screenSize = screenSize
    }

    func tap(x: Double, y: Double) -> TapResult {
        let orientation = BJPrivateXCTest.interfaceOrientation(of: app())
        return touch.tap(x: x, y: y, size: screenSize(), orientation: orientation) ? .ok : .stale
    }

    func drain() {}
}

/// A touch the app synthesizes in its own process, asked for over `InAppTapClient`.
///
/// The touch is delivered to the app's own windows only: whatever another process draws over them,
/// a system alert above all, is not hit, and the touch never passes the system's touch pipeline, so
/// no drop can happen for the host to judge. Its window in the ledger spans the app's own reply.
final class InAppTapSynthesizer: TapSynthesizing {
    let mode = TapSynthesisMode.inApp
    private let client: InAppTapClient

    init(client: InAppTapClient) { self.client = client }

    /// Throws: `TapSynthesisUnavailable` when the launched app never answers the channel.
    func awaitApp(within timeout: TimeInterval) throws {
        do {
            try client.awaitAnswer(within: timeout)
        } catch let failure as InAppTapClient.Unavailable {
            throw TapSynthesisUnavailable(mode: mode, reason: failure.description)
        }
    }

    func tap(x: Double, y: Double) -> TapResult {
        let (delivered, _) = SynthesisLedger.shared.mark { client.tap(x: x, y: y) }
        return delivered ? .ok : .stale
    }

    func drain() {}
}

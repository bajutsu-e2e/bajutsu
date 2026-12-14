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

}

/// Digitizer events from the runner into the Simulator's HID event system.
///
/// The event system confirms nothing, so this route cannot vouch for a touch's delivery: it marks
/// no ledger window, its replies carry no `synthesisId`, and the host does not judge them for a
/// drop (BE-0462). It skips XCUITest's idle wait and interruption handling.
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

}

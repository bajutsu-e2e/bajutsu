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
    // Every mode but `public` runs XCUITest's own pre-event work, taps a handle at XCUITest's own hit
    // point and reads the executor's lean tree, so those are required alongside the mode's route.
    if mode != .public {
        if let reason = BJPrivateXCTest.preEventUnavailableReason() { throw unavailable(reason) }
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
            return InAppTapSynthesizer(client: try InAppTapClient(launchEnvironment: launchEnvironment), app: app)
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

    func tap(x: Double, y: Double, taps: Int, duration: Double) -> TapDelivery {
        let point = app().coordinate(withNormalizedOffset: CGVector(dx: 0, dy: 0))
            .withOffset(CGVector(dx: x, dy: y))
        SynthesisLedger.shared.mark {
            if duration > 0 {
                point.press(forDuration: duration)
            } else if taps >= 2 {
                point.doubleTap()
            } else {
                point.tap()
            }
        }
        return .delivered
    }
}

/// The gap between the touches of a multi-tap on the fast routes: well inside the system's
/// double-tap interval, and long enough that the two touches are two, not one bounced touch.
let multiTapGap: TimeInterval = 0.06

/// Digitizer events from the runner into the Simulator's HID event system.
///
/// The touch takes the system's own touch path from the event system on, as a finger's does:
/// whatever is frontmost at the point receives it, a system alert or the keyboard included. Its
/// ledger window spans the dispatch, so a drop the event system logs inside it is judged against
/// it (BE-0462).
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

    func tap(x: Double, y: Double, taps: Int, duration: Double) -> TapDelivery {
        let orientation = BJPrivateXCTest.interfaceOrientation(of: app())
        let size = screenSize()
        return SynthesisLedger.shared.markDelivery {
            for index in 0..<max(taps, 1) {
                if index > 0 { Thread.sleep(forTimeInterval: multiTapGap) }
                guard touch.press(x: x, y: y, size: size, orientation: orientation, hold: duration) else {
                    return .failed("the HID event system did not build the touch at (\(x), \(y))")
                }
            }
            return .delivered
        }
    }
}

/// A touch the app synthesizes in its own process, asked for over `InAppTapClient`.
///
/// The app delivers it only to a view it draws itself, in the window a real touch would reach, and
/// only while it is the active app. Anything else it answers as out of reach without delivering,
/// and the provider sends that tap through XCUITest (`XcuitestElementProvider.route`). The touch
/// never passes the system's touch pipeline, so no drop can happen for the host to judge; its
/// ledger window spans the app's own reply.
final class InAppTapSynthesizer: TapSynthesizing {
    let mode = TapSynthesisMode.inApp
    private let client: InAppTapClient

    init(client: InAppTapClient, app: @escaping () -> XCUIApplication) {
        self.client = client
        client.appRunning = { app().state == .runningForeground }
    }

    /// Throws: `TapSynthesisUnavailable` when the launched app never answers the channel.
    func awaitApp(within timeout: TimeInterval) throws {
        do {
            try client.awaitAnswer(within: timeout)
        } catch let failure as InAppTapClient.Unavailable {
            throw TapSynthesisUnavailable(mode: mode, reason: failure.description)
        }
    }

    func tap(x: Double, y: Double, taps: Int, duration: Double) -> TapDelivery {
        SynthesisLedger.shared.markDelivery { client.tap(x: x, y: y, taps: taps, duration: duration) }
    }
}

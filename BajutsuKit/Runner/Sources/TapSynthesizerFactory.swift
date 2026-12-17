import BajutsuRunner
import XCTest

/// Builds the one synthesizer the runner uses for its whole life.
///
/// `inApp`'s channel is only checked here for its configuration; whether the app answers is known
/// only once it has launched, which `InAppTapSynthesizer.awaitApp` checks before the runner serves.
///
/// Throws: `TapSynthesisUnavailable`, naming what is missing.
internal func makeTapSynthesizer(
    mode: TapSynthesisMode,
    app: @escaping () -> XCUIApplication,
    screenSize: @escaping () -> (width: Double, height: Double),
    launchEnvironment: [String: String]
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

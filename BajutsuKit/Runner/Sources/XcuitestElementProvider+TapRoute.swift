import BajutsuRunner
import XCTest

extension XcuitestElementProvider {
    internal var tapSynthesis: TapSynthesisMode { self.synthesizer.mode }

    /// The route a tap starts on: the chosen one, except that the in-app channel lives only in the
    /// app the runner launched, so under `inApp` a tap inside an `enterApp` block or on a device
    /// group's other app goes through XCUITest.
    ///
    /// The whole routing rule for a fast mode (BE-0409), every branch decided before a touch is
    /// sent, never by trying one route and retrying on another:
    ///
    /// 1. XCUITest's own pre-event work runs first, as inside `tap()`: the wait for the app to go
    ///    idle, then the check for an interrupting system alert, which hands one to the
    ///    interruption monitors. When that check leaves an interruption unhandled, the tap goes
    ///    through XCUITest, which reports it exactly as `public` does.
    /// 2. A handle tap aims at XCUITest's own hit point behind `isReachable`'s refusal. An element
    ///    of a presented browser, or one whose hit point XCUITest cannot read, goes through XCUITest.
    /// 3. `inApp` sends a tap only to a view the app itself draws, while it is the active app; the
    ///    app answers any other target (a system alert in front, the keyboard, a view another
    ///    process draws) as out of reach without delivering, and that tap goes through XCUITest.
    /// 4. Neither fast route sends a tap on TipKit's dismiss scrim (`TapSynthesisMode.takesOwnRoute`).
    internal var routeSynthesizer: TapSynthesizing {
        if self.synthesizer.mode == .inApp, self.appStack.count > 1 || !self.baseIsLaunchedApp {
            return self.publicTap
        }
        return self.synthesizer
    }

    internal static func logRoute(_ message: String) {
        FileHandle.standardError.write(Data("bajutsu runner: tap route: \(message)\n".utf8))
    }

    /// Switches every tap to *mode*'s route for the rest of the runner's life.
    ///
    /// Throws: `TapSynthesisUnavailable` when this runner cannot deliver taps that way.
    internal func selectTapSynthesis(_ mode: TapSynthesisMode, launchEnvironment: [String: String]) throws {
        // The provider owns the closure's holder, so it cannot outlive it; `weak` would need an invented fallback.
        // swiftlint:disable unowned_variable_capture
        self.synthesizer = try makeTapSynthesizer(
            mode: mode,
            app: { [unowned self] in self.app },
            screenSize: { [unowned self] in self.screenSize() },
            launchEnvironment: launchEnvironment
        )
        // swiftlint:enable unowned_variable_capture
    }

    /// Waits for the launched app to answer the `inApp` channel; a no-op for every other mode.
    ///
    /// Throws: `TapSynthesisUnavailable` when it never does.
    internal func awaitTapSynthesis(within timeout: TimeInterval) throws {
        try (self.synthesizer as? InAppTapSynthesizer)?.awaitApp(within: timeout)
    }

    /// Rule 1's pre-event work for a fast tap on *element*, read against *snapshot*.
    ///
    /// False when XCUITest left an interruption unhandled, and when a monitor answered one: answering an alert
    /// can move or replace what the tap aims at, and XCUITest's own `tap()` resolves it again, so
    /// that tap goes through XCUITest too.
    internal func preparedForEvent(_ element: XCUIElement, snapshot: AnyObject) -> Bool {
        let monitorRuns: Int = InterruptionMonitorActivity.runs
        // The Objective-C out-parameter is typed `NSString`.
        // swiftlint:disable:next legacy_objc_type
        var failure: NSString?
        guard BJPrivateXCTest.interruptionsClear(for: element, snapshot: snapshot, failure: &failure) else {
            let reason: String = failure.map { $0 as String } ?? "no reason"
            Self.logRoute("the interruption check did not clear (\(reason)); tapping through XCUITest")
            return false
        }
        guard InterruptionMonitorActivity.runs == monitorRuns else {
            Self.logRoute("an interruption monitor answered an alert; tapping through XCUITest")
            return false
        }
        return true
    }
}

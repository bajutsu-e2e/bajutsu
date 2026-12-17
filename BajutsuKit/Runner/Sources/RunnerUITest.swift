import BajutsuRunner
import Foundation
import XCTest

/// The resident XCUITest runner (BE-0019).
///
/// Python's `XcuitestEnvironment` starts this via
/// `xcodebuild test-without-building`; it launches the app under test by the forwarded bundle id,
/// serves the loopback actuation endpoints, and stays alive until the Python side tears it down.
internal final class RunnerUITest: XCTestCase {
    private static let launchTimeout: TimeInterval = 90
    /// How long the launched app has to open the `inApp` channel: it does so from its entry point,
    /// so a healthy app answers within its first frames, and this bounds a build that never will.
    private static let inAppChannelTimeout: TimeInterval = 10

    // Set once the server has bound its port. Before that, any recorded failure is a *startup*
    // failure (see `record(_:)`); after it, a recorded soft failure is an operational blip that
    // `continueAfterFailure` tolerates.
    private var serving: Bool = false

    override internal func record(_ issue: XCTIssue) {
        super.record(issue)
        // A route that must report a soft failure as its outcome collects it here (BE-0487).
        RecordedIssues.shared.record(issue.compactDescription)
        // A failure recorded before the server binds is a startup failure — chiefly the intermittent
        // iOS 26 launch/attach timeout ("Failed to launch …: Timed out attempting to launch app"),
        // which XCUITest gives its own ~39s ceiling. It leaves the runner unusable: the health server
        // below never binds, and — worse — the `xcodebuild` host does not always exit promptly once
        // the test unwinds, so the Python cold-spawn wait burns its whole 300s ceiling on a runner
        // that will never come up, a stall that earns no retry. Exit at once so the Python side
        // observes a dead process and retries with a fresh cold spawn; the launch timeout is
        // intermittent, so a retry usually lands. Once resident (`serving`), a recorded soft failure
        // is the operational blip `continueAfterFailure` deliberately tolerates and must NOT end the
        // runner (`APIHandler` already contains it at each handler boundary).
        guard !self.serving else {
            return
        }
        let message: String = """
            bajutsu runner: startup failure before the server bound — exiting for a fresh cold spawn: \
            \(issue.compactDescription)

            """
        FileHandle.standardError.write(Data(message.utf8))
        _exit(EXIT_FAILURE)
    }

    internal func testServeUntilTornDown() throws {
        self.prepareToServe()

        let app: XCUIApplication
        if let bundleId = RunnerServer.forwardedBundleId {
            app = XCUIApplication(bundleIdentifier: bundleId)
        } else {
            app = XCUIApplication()
        }
        if RunnerServer.forwardedAttach {
            // BE-0455: drive the process the operator already has open. No launch, so no launch env
            // or arguments to apply and no launch hang for the watchdog below to catch. An app that
            // exited after Python's probe, or sits in the background, would serve an empty tree under
            // a healthy runner; failing before the server binds exits through `record(_:)` instead,
            // so the one attach spawn fails loudly with this line in its log tail.
            guard app.state == .runningForeground else {
                let name: String = RunnerServer.forwardedBundleId ?? "the app"
                XCTFail(
                    """
                    bajutsu attach: \(name) is not running in the foreground \
                    (XCUIApplication.State \(app.state.rawValue))
                    """
                )
                return
            }
            try self.serve(app)
            return
        }
        for (key, value) in RunnerServer.forwardedLaunchEnvironment {
            app.launchEnvironment[key] = value
        }
        app.launchArguments += RunnerServer.forwardedLaunchArguments
        if RunnerServer.forwardedOrientationReset {
            XCUIDevice.shared.orientation = .portrait
        }

        // Backstop for the rarer shape of the iOS 26 launch flake: a launch that hangs *silently* —
        // `launch()` never returns and never records a failure, so `record(_:)` above never fires and
        // the server below never binds. (The common shape — a launch that times out and *records* a
        // failure at XCUITest's own ~39s ceiling — is caught by `record(_:)`.) Without this, a silent
        // hang would leave the Python cold-spawn wait to burn its whole 300s ceiling with no retry.
        // The watchdog force-exits the runner if `launch()` overruns, turning the hang into the fast
        // process exit the Python side retries with a fresh cold spawn. `launch()` is fast once the
        // XCTest host is up — host boot, the slow part of a cold start, is already done here — so the
        // ceiling clears a healthy launch by a wide margin and fires only on a true hang.
        let launchWatchdog: LaunchWatchdog = .init(timeout: Self.launchTimeout)
        app.launch()
        launchWatchdog.disarm()
        try self.serve(app)
    }

    /// Serve the loopback endpoints over `app` until Python terminates the process at teardown.
    private func serve(_ app: XCUIApplication) throws {
        let provider: XcuitestElementProvider = .init(app: app)
        // The tap route is fixed before the server binds, so a mode this runner cannot deliver
        // fails the spawn with its reason through `record(_:)` rather than serving another mode's
        // taps under the requested one's name (BE-0409).
        do {
            let mode: TapSynthesisMode = try .from(environment: ProcessInfo.processInfo.environment)
            try provider.selectTapSynthesis(mode, launchEnvironment: RunnerServer.forwardedLaunchEnvironment)
            try provider.awaitTapSynthesis(within: Self.inAppChannelTimeout)
            provider.scrollVelocity = try .from(environment: ProcessInfo.processInfo.environment)
        } catch {
            XCTFail("bajutsu runner: \(error)")
            return
        }
        let server: RunnerServer = .init(provider: provider, tapSynthesis: provider.tapSynthesis)
        let port: UInt16 = try server.startFromEnvironment()
        XCTAssertGreaterThan(port, 0, "runner server did not bind a port")
        // Resident from here: the runner is healthy, so later recorded soft failures are operational
        // and `record(_:)` must stop force-exiting on them.
        self.serving = true
        defer { server.stop() }

        // Stay resident: pump the main run loop (servicing the server thread's
        // DispatchQueue.main work) until Python terminates the process at teardown. Each turn is
        // contained, because XCTest raises a deferred test interruption as the turn returns —
        // outside every handler boundary (`ResidentLoop`).
        while true {
            ResidentLoop.runTurn {
                RunLoop.current.run(mode: .default, before: Date(timeIntervalSinceNow: 1))
            }
        }
    }

    /// Set up the test before anything launches.
    private func prepareToServe() {
        // The runner is a resident server handling many operations over one long-lived test method,
        // so a single soft XCUITest failure (e.g. a pinch/rotate on a small element that XCUITest
        // flags but still performs) must not end the test and tear the server down — that would
        // leave every later request with "connection refused". This covers only *recorded* soft
        // failures; a *raised* NSException (an interaction or an `app.snapshot()` query that fails
        // when the screen is in flux — "No matches found", a failed snapshot) unwinds past this and
        // would abort the runner regardless. `APIHandler` catches that at every handler boundary
        // (`caught`: actuation → stale, query → empty screen, screenshot → 500), so the two
        // together keep the runner serving; a genuinely failed operation still surfaces to the Python
        // side through its response status. XCUIAutomation's own failures interrupt the test
        // regardless of this flag; `serve` contains that interruption (`ResidentLoop`).
        self.continueAfterFailure = true

        // Take the answer to an out-of-process system prompt away from XCUITest. Before it
        // synthesizes any element interaction — and before some application-level queries — XCUITest
        // resolves whatever alert is interrupting; with no monitor registered it falls back to its
        // own default handler, which taps the alert's **default** button. Measured on iOS 18.6, that
        // grants the notification authorization request ("Allow") the moment any tap lands while the
        // request is up: the opposite of the scenario's own policy, invisible to the run (no step
        // fails, no `AlertEvent` is reported), and intermittent, since it depends on an interaction
        // coinciding with the prompt.
        //
        // The monitor answers instead, by the labels `InterruptionPolicy` carries — every one of
        // them resolved on the Python side from the scenario's `systemAlertHandling` and pushed over
        // `POST /interruptionPolicy`. It must actually press a button rather than merely claim the
        // alert: XCUITest verifies the interruption cleared, and a monitor that returns `true` while
        // the alert is still up is re-invoked on the very next interaction — in a resident runner
        // that serves queries continuously, an unbounded loop that takes the runner down with it
        // (measured). Declining (`false`) when no rule identifies this alert is therefore the only
        // safe fallback: it hands the alert back to XCUITest's default handler, which is what
        // happened before this monitor existed and does clear it. Since BE-0406 Unit 2b, a decline
        // the policy `governs` is recorded before it happens, so the step or `expect` that met it
        // can fail by name instead of continuing as if nothing had answered on the scenario's
        // behalf.
        let monitorPurpose: String = "bajutsu: the scenario's policy answers system alerts"
        _ = self.addUIInterruptionMonitor(withDescription: monitorPurpose) { alert in
            InterruptionMonitor.answer(alert)
        }
    }

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}

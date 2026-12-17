import BajutsuRunner
import XCTest

extension XcuitestElementProvider {
    private static let appForegroundTimeout: TimeInterval = 10

    internal func appState() -> AppRunState {
        // One property read, no query: `XCUIApplication.state` is the process's own state, which is
        // why it distinguishes what an element tree cannot. A `background` step leaves the app in one
        // of the two background cases, never `notRunning` (BE-0424).
        switch self.app.state {
        case .notRunning:
            return .notRunning

        case .runningBackgroundSuspended:
            return .runningBackgroundSuspended

        case .runningBackground:
            return .runningBackground

        case .runningForeground:
            return .runningForeground

        default:
            return .unknown
        }
    }

    internal func enterApp(bundleId: String) -> AppActivationResult {
        let target: XCUIApplication = .init(bundleIdentifier: bundleId)
        target.activate()
        guard self.waitForForeground(target) else {
            // `target` never reached the foreground, so what the device settled into is unknown —
            // re-activate the app already on the stack top (never popped, since `target` was never
            // pushed) so every step after this failure still has a known foreground to act
            // against, the same guarantee `leaveApp` gives on its own failure path.
            self.app.activate()
            return .notForeground
        }
        self.appStack.append(target)
        return .ok
    }

    internal func leaveApp() -> AppActivationResult {
        // no matching enterApp; see the protocol doc
        guard self.appStack.count > 1 else {
            return .ok
        }
        self.appStack.removeLast()
        self.app.activate()
        return self.waitForForeground(self.app) ? .ok : .notForeground
    }

    internal func targetApp(bundleId: String) {
        // The base only: an open `enterApp` block keeps addressing its own app above it, and
        // nothing is activated, so the app in front is still whatever the scenario put there.
        self.appStack[0] = XCUIApplication(bundleIdentifier: bundleId)
        // A device group's turn back to the launched app takes its channel again; an unknown
        // launched bundle (the scheme's default app) keeps every other app on XCUITest.
        self.baseIsLaunchedApp = bundleId == RunnerServer.forwardedBundleId
    }

    internal func openUrl(_ url: String) -> AppOpenResult {
        guard let parsed = URL(string: url) else {
            return .notOpened("not a URL: \(url)")
        }
        guard #available(iOS 16.4, *) else {
            return .unsupported
        }
        // Mid-scenario `app` is usually in front already, so the foreground wait below cannot show
        // the system accepted the URL. A failure `open(_:)` records is a soft XCTIssue
        // `continueAfterFailure` swallows, so collect it around the call and report it as the reason;
        // a raised exception reaches `APIHandler.openUrl`'s catch instead (BE-0487).
        let target: XCUIApplication = self.app
        let issues: [String] = RecordedIssues.shared.collect { target.open(parsed) }
        if let first = issues.first {
            return .notOpened(first)
        }
        return self.waitForForeground(target) ? .ok : .notForeground
    }

    /// Wait for `target` to reach `.runningForeground`, within the bounded window.
    ///
    /// The spike measured the window as generous. XCTest's own wait rather than a `Thread.sleep` poll: this runs on the
    /// main thread, and a sleeping main thread can keep the state change from ever reaching
    /// `target.state`, so an app already in front is reported as not.
    private func waitForForeground(_ target: XCUIApplication) -> Bool {
        target.wait(for: .runningForeground, timeout: Self.appForegroundTimeout)
    }
}

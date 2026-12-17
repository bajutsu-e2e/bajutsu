import Foundation

/// How the runner delivers a tap (BE-0409), chosen once at startup from `BAJUTSU_TAP_SYNTHESIS`.
///
/// `public` is XCUITest's own `tap()`. The other two bypass the test daemon's post-delivery wait,
/// which is most of a tap's cost, through private API or through the app itself, so each one can
/// break on an Xcode or iOS update and each one is opt-in. The host sends the variable only for a
/// mode other than `public`, so an older host keeps today's behavior.
public enum TapSynthesisMode: String, CaseIterable, Sendable {
    /// `XCUIElement.tap()` / `XCUICoordinate.tap()`, the public API only.
    case `public` = "public"
    /// Digitizer events dispatched into the Simulator's HID event system from the runner.
    case hid = "hid"
    /// A touch the app synthesizes inside its own process, asked for over a loopback channel that
    /// BajutsuKit serves in a Debug build.
    case inApp = "inApp"

    /// The error for a value that names no mode.
    public struct Unknown: Error, CustomStringConvertible {
        /// The value the environment carried.
        public let value: String

        /// The message naming the bad value and the known modes.
        public var description: String {
            let known: String = TapSynthesisMode.allCases.map(\.rawValue).joined(separator: ", ")
            return "\(TapSynthesisMode.environmentKey)=\(self.value) is not a tap synthesis mode (one of \(known))"
        }
    }

    /// The runner environment variable that selects the mode.
    public static let environmentKey: String = "BAJUTSU_TAP_SYNTHESIS"

    /// The identifier TipKit gives the scrim behind a tip, which the host's tip guard taps.
    public static let tipDismissRegionID: String = "PopoverDismissRegion"

    /// The mode *environment* selects; `public` when it names none.
    ///
    /// - Throws: `Unknown` for any other value, rather than falling back to `public`: a typo would
    ///   otherwise run a whole suite at a speed and on a route nobody asked for.
    public static func from(environment: [String: String]) throws -> Self {
        guard let raw = environment[Self.environmentKey] else {
            return .public
        }
        guard let mode = Self(rawValue: raw) else {
            throw Unknown(value: raw)
        }
        return mode
    }

    /// Whether a handle tap on the element with *identifier* may take this mode's own route; false
    /// sends it through XCUITest, decided before any touch is sent.
    ///
    /// Both fast routes leave out TipKit's scrim: the tip guard reads the screen again at once to
    /// retry the step the tip blocked, and neither route's answer waits for the tip to leave. The
    /// event system never answers once the app has taken a touch, and the app answers `inApp` once
    /// the lift is in UIKit's queue: measured on an iPhone SE (3rd generation) iOS 18.6 Simulator,
    /// the re-read still found the tip in 4 of 10 `inApp` runs. XCUITest's tap ends with the app's
    /// idle wait.
    public func takesOwnRoute(forHandleTapOn identifier: String?) -> Bool {
        switch self {
        case .public:
            return false

        case .hid, .inApp:
            return identifier != Self.tipDismissRegionID
        }
    }
}

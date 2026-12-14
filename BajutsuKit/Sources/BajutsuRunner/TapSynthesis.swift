import Foundation

/// How the runner delivers a tap (BE-0409), chosen once at startup from `BAJUTSU_TAP_SYNTHESIS`.
///
/// `public` is XCUITest's own `tap()`. The other three bypass the test daemon's post-delivery wait,
/// which is most of a tap's cost, through private API or through the app itself, so each one can
/// break on an Xcode or iOS update and each one is opt-in. The host sends the variable only for a
/// mode other than `public`, so an older host keeps today's behavior.
public enum TapSynthesisMode: String, CaseIterable, Sendable {
    /// `XCUIElement.tap()` / `XCUICoordinate.tap()`, the public API only.
    case `public`
    /// A raw touch record handed to the test daemon's event synthesizer, answered before the daemon
    /// confirms it; the next touch waits for that confirmation, so two touches never overlap.
    case eventPath
    /// Digitizer events dispatched into the Simulator's HID event system from the runner.
    case hid
    /// A touch the app synthesizes inside its own process, asked for over a loopback channel that
    /// BajutsuKit serves in a Debug build.
    case inApp

    /// The runner environment variable that selects the mode.
    public static let environmentKey = "BAJUTSU_TAP_SYNTHESIS"

    public struct Unknown: Error, CustomStringConvertible {
        public let value: String
        public var description: String {
            let known = TapSynthesisMode.allCases.map(\.rawValue).joined(separator: ", ")
            return "\(TapSynthesisMode.environmentKey)=\(value) is not a tap synthesis mode (one of \(known))"
        }
    }

    /// The mode *environment* selects; `public` when it names none.
    ///
    /// Throws: `Unknown` for any other value, rather than falling back to `public`: a typo would
    /// otherwise run a whole suite at a speed and on a route nobody asked for.
    public static func from(environment: [String: String]) throws -> TapSynthesisMode {
        guard let raw = environment[environmentKey] else { return .public }
        guard let mode = TapSynthesisMode(rawValue: raw) else { throw Unknown(value: raw) }
        return mode
    }
}

/// One tap route, chosen once at startup, that every runner tap goes through: `/tap` by point,
/// `/tap` by handle, and the `/scenario` executor.
public protocol TapSynthesizing: AnyObject {
    var mode: TapSynthesisMode { get }

    /// Taps once at (*x*, *y*), in the app window's points, and marks the touch in the synthesis
    /// ledger as far as the route can vouch for its delivery (BE-0462); a route that cannot leaves
    /// it unmarked, so the reply carries no `synthesisId` and the host does not judge it.
    func tap(x: Double, y: Double) -> TapResult

    /// Returns once no touch this route started is still being delivered. Called before every
    /// other synthesis, so a touch never overlaps the next one.
    func drain()
}

/// The `/scenario` executor's own share of a step, set by the tap synthesis mode (BE-0409).
///
/// The three non-public routes already trade XCUITest's guarantees for speed, so the executor's
/// timing-sensitive shortcuts ride with them rather than behind switches of their own; `public`
/// keeps today's executor exactly.
struct ExecutorTuning: Equatable {
    /// Reads through `ElementProviding.queryResolvableElements()`, which may ask for fewer attributes
    /// than `queryElements()`.
    var leanRead = false
    /// A tap resolves against the previous step's last read when nothing actuated since.
    var reuseSnapshot = false
    /// The cadence of a wait's reads for `fastPollWindowMs` after an actuation; nil keeps
    /// `pollInterval` throughout.
    var fastPollInterval: Double?
    var fastPollWindowMs = 0.0

    init() {}

    init(mode: TapSynthesisMode) {
        guard mode != .public else { return }
        leanRead = true
        reuseSnapshot = true
        // Measured on an iPhone 17 Pro Simulator (BE-0409): the landmark of a tab switch shows within
        // a few reads of the tap, so polling at 5 ms for the first second finds it a cadence sooner.
        fastPollInterval = 0.005
        fastPollWindowMs = 1000
    }
}

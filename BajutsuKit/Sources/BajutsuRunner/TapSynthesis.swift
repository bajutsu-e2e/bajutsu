import Foundation

/// How the runner delivers a tap (BE-0409), chosen once at startup from `BAJUTSU_TAP_SYNTHESIS`.
///
/// `public` is XCUITest's own `tap()`. The other two bypass the test daemon's post-delivery wait,
/// which is most of a tap's cost, through private API or through the app itself, so each one can
/// break on an Xcode or iOS update and each one is opt-in. The host sends the variable only for a
/// mode other than `public`, so an older host keeps today's behavior.
public enum TapSynthesisMode: String, CaseIterable, Sendable {
    /// `XCUIElement.tap()` / `XCUICoordinate.tap()`, the public API only.
    case `public`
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

    /// The identifier TipKit gives the scrim behind a tip, which the host's tip guard taps.
    public static let tipDismissRegionID = "PopoverDismissRegion"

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
        case .public: return false
        case .hid, .inApp: return identifier != Self.tipDismissRegionID
        }
    }
}

/// What a tap route did with one tap.
public enum TapDelivery: Equatable, Sendable {
    /// Sent, and marked in the synthesis ledger as one actuation (BE-0462).
    case delivered
    /// Nothing was sent, because what is at the point is not something this route reaches (a
    /// system alert over the app, the keyboard, a view another process draws). The caller sends the
    /// tap through the `public` route instead, by the rule `XcuitestElementProvider` states.
    case outOfReach(String)
    /// Nothing usable was sent; logged with *reason*.
    case failed(String)
}

/// One tap route, chosen once at startup, that every runner tap goes through: `/tap` by point,
/// `/tap` by handle, and the `/scenario` executor.
public protocol TapSynthesizing: AnyObject {
    var mode: TapSynthesisMode { get }

    /// Taps *taps* times at (*x*, *y*), in the app window's points, each touch held *duration*
    /// seconds. Only a touch the route actually sent is marked in the synthesis ledger; one it
    /// refused or never sent is closed with an abort marker, so the host never judges it delivered.
    func tap(x: Double, y: Double, taps: Int, duration: Double) -> TapDelivery
}

/// Thrown inside a ledger window when the route sent nothing, so the window closes as aborted.
public struct TapNotSent: Error {
    public let delivery: TapDelivery
    public init(_ delivery: TapDelivery) { self.delivery = delivery }
}

extension SynthesisLedger {
    /// Runs *send* in one actuation window, closing it as aborted unless *send* delivered.
    public func markDelivery(_ send: () -> TapDelivery) -> TapDelivery {
        do {
            return try mark {
                let delivery = send()
                guard delivery == .delivered else { throw TapNotSent(delivery) }
                return delivery
            }.value
        } catch let notSent as TapNotSent {
            return notSent.delivery
        } catch {
            return .failed("\(error)")
        }
    }
}

/// The `/scenario` executor's own share of a step, set by the tap synthesis mode (BE-0409).
///
/// The non-public routes already trade XCUITest's guarantees for speed, so the executor's
/// timing-sensitive shortcuts ride with them rather than behind switches of their own; `public`
/// keeps today's executor exactly.
struct ExecutorTuning: Equatable {
    /// Reads through `ElementProviding.queryResolvableElements()`, which may ask for fewer attributes
    /// than `queryElements()`.
    var leanRead = false
    /// The cadence of a wait's reads for `fastPollWindowMs` after an actuation; nil keeps
    /// `pollInterval` throughout.
    var fastPollInterval: Double?
    var fastPollWindowMs = 0.0

    init() {}

    init(mode: TapSynthesisMode) {
        guard mode != .public else { return }
        leanRead = true
        // Measured on an iPhone 17 Pro Simulator (BE-0409): the landmark of a tab switch shows within
        // a few reads of the tap, so polling at 5 ms for the first second finds it a cadence sooner.
        fastPollInterval = 0.005
        fastPollWindowMs = 1000
    }
}

import BajutsuRunner
import XCTest

extension XcuitestElementProvider {
    /// The most times `gesture` re-issues a dropped pinch/rotate before giving up (a genuinely
    /// no-op gesture then still returns, and the run's `expect` fails loudly rather than looping).
    private static let maxGestureAttempts: Int = 4

    /// How fast the scroll drag traverses, in points per second — the whole of what makes the
    /// gesture non-inertial (BE-0400).
    ///
    /// A drag traversed fast enough lifts with the momentum that speed implies, and iOS carries the
    /// scroll view on past the endpoints: measured on an iPhone 17 Pro (iOS 26.5), `.default`
    /// overshot a request by +133 points on a full-size step and by +225 on a small one, leaving a
    /// floor of ~269 points below which no step travelled however little it asked for.
    ///
    /// The speed that fails first is the one a *short* drag fails at, not a long one, which is why
    /// this is set well under where a full-size step still looks correct. At 400 an 875-point
    /// viewport's 0.6 step was exact while its 0.05 step flung 5x; at 300 the 0.05 step was exact
    /// while a 17-point drag flung 9x and a 26-point one flung on some repeats and not others. At
    /// 200 and at 100, every step from 17 points to 525 came back exactly 10.0 points short of its
    /// request, and the two speeds agreed to the point. Small steps are precisely what `scroll`'s `amount` and
    /// the overshoot recovery ask for, so the value is chosen where they hold, at a cost of ~0.9s on a full-size step.
    ///
    /// The drag is the whole gesture. An earlier `thenHoldForDuration`, meant to settle the view
    /// before lift, changed nothing at 0.0, 0.3, or 1.0 seconds, at this speed or at `.default`, so
    /// it is not part of the contract and is not spent.
    private static let scrollVelocity: XCUIGestureVelocity = .init(rawValue: scrollPointsPerSecond)

    private static let scrollPointsPerSecond: CGFloat = 200

    /// How long the scroll drag presses before it starts travelling.
    ///
    /// Held at the value the gesture
    /// has always used: dropping it to zero measurably widened the shortfall below (BE-0400).
    private static let scrollPressDuration: TimeInterval = 0.1

    /// How long `swipe` presses before it starts travelling.
    private static let swipePressDuration: TimeInterval = 0.1

    /// The `taps` count from which a tap is synthesized as a double tap.
    private static let doubleTapCount: Int = 2

    private static func result(of delivery: TapDelivery) -> TapResult {
        switch delivery {
        case .delivered:
            return .ok

        case .outOfReach, .failed:
            return .stale
        }
    }

    // Whether a tap would reach `element` right now: its frame's center — the point the orchestrator's
    // own on-screen test aims at, matching the web guard's point-based question (`_point_hits`,
    // playwright.py) — must be inside `appFrame`, the stable window/screen bounds `screenSize()`
    // above already uses, *and* XCUITest's own `isHittable` must agree nothing covers it. (Only the
    // browser route below taps that geometric center; `element.tap()` uses XCUITest's own hit point, as
    // `tap`'s BE-0407 Unit 8 note records.)
    //
    // A center past the screen edge is refused rather than handed to `XCUIElement.tap()`, whose own
    // scroll-into-view then taps at the end of a scroll it does not let settle. Measured on an
    // iPhone 17 Pro iOS 26.5 Simulator: a List row whose center sat 2 pt below the 874-pt screen,
    // behind the floating tab bar, was scrolled ~400 pt by XCUITest and the tap was lost in 2 of 3
    // runs, while the manifest recorded one accepted tap. Refused here, the driver's bounded
    // scroll-and-retry (`_tap_with_recovery`, whose `scroll_until_tappable` stop condition already
    // requires a center inside the viewport) reaches the same row deterministically — the path an
    // on-screen, covered target already takes, so the two cases no longer depend on where the fold
    // happens to fall.
    //
    // One shared predicate, not one copy per caller, so `tap` and `isHittable(backingElement:)` —
    // which the recovery loop requires to agree — cannot drift apart on this question.
    private func isReachable(_ element: XCUIElement) -> Bool {
        let frame: CGRect = element.frame
        return self.appFrame.contains(CGPoint(x: frame.midX, y: frame.midY)) && element.isHittable
    }

    internal func tap(backingElement: AnyObject, taps: Int, duration: TimeInterval) -> TapResult {
        guard let backing = backingElement as? PositionPathBacking else {
            return .notFound
        }
        let route: TapSynthesizing = self.routeSynthesizer
        if backing.root == .app, route.mode.takesOwnRoute(forHandleTapOn: backing.recorded.identifier) {
            switch self.fastTap(backing, route: route, taps: taps, duration: duration) {
            case .done(let result):
                return result

            case .throughXCUITest:
                break
            }
        }
        guard let element = self.liveElement(for: backing) else {
            return .stale
        }
        guard self.isReachable(element) else {
            return .notHittable
        }
        // A browser element is actuated at its own point rather than through the element (BE-0396).
        // `XCUIElement.tap()` reaches the page content across the process boundary but is silently
        // dropped by the browser's own chrome — a resolved, hittable Close button simply does not
        // dismiss — whereas the coordinate tap the element's frame yields lands on both. The frame
        // is read live here, not from the snapshot, so a browser still animating in is tapped where
        // it now is; the coordinate space is the app's own, which the guard above already tests
        // against `appFrame`.
        //
        // BE-0407 Unit 8 proposed generalizing this route to every element, on the premise that
        // `liveElement(for:)`'s own verification above made the coordinate substitution free of
        // staleness risk. Two review rounds found that premise incomplete: `element.isHittable` above
        // checks XCUITest's own hit point for the element (which honours a custom
        // `accessibilityActivationPoint` and can differ from the frame's geometric center under
        // partial occlusion), while a coordinate tap always lands on that geometric center — a
        // silent `.ok` for a tap that actually landed on whatever covers the center, on an element
        // whose real hit point was clear. Reverted to the Safari-only route pending a design that
        // reconciles the two points, rather than risking a silent mis-tap on every element.
        let target: Tappable =
            backing.root == .safariViewService
            ? self.coordinate(Double(element.frame.midX), Double(element.frame.midY))
            : element
        synthesize {
            if duration > 0 {
                target.press(forDuration: duration)
            } else if taps >= Self.doubleTapCount {
                target.doubleTap()
            } else {
                target.tap()
            }
        }
        return .ok
    }

    internal func isHittable(backingElement: AnyObject) -> TapResult {
        guard let backing = backingElement as? PositionPathBacking else {
            return .notFound
        }
        guard let element = self.liveElement(for: backing) else {
            return .stale
        }
        // The same question the tap above asks in its own mode, so the recovery loop's check and
        // the tap it guards cannot disagree.
        if self.synthesizer.mode != .public, backing.root == .app, let snapshot = try? element.snapshot() {
            switch self.reachableHitPoint(element, snapshot: snapshot) {
            case .unreachable:
                return .notHittable

            case .gone:
                return .stale

            case .at, .unreadable:
                break
            }
        }
        return self.isReachable(element) ? .ok : .notHittable
    }

    internal func tapPoint(x pointX: Double, y pointY: Double) -> TapResult {
        self.tapPoint(x: pointX, y: pointY, taps: 1, duration: 0)
    }

    internal func tapPoint(x pointX: Double, y pointY: Double, taps: Int, duration: TimeInterval) -> TapResult {
        let route: TapSynthesizing = self.routeSynthesizer
        let throughXCUITest: () -> TapResult = {
            Self.result(of: self.publicTap.tap(x: pointX, y: pointY, taps: taps, duration: duration))
        }
        guard route.mode != .public else {
            return throughXCUITest()
        }
        BJPrivateXCTest.waitForIdleBeforeEvent(of: self.app)
        // A coordinate tap is checked against the app as a whole, as `XCUICoordinate.tap()` does,
        // on the app's snapshot as XCUITest last resolved it, or a fresh lean one when it has none.
        guard
            let appSnapshot = (BJPrivateXCTest.resolvedSnapshot(of: self.app) as AnyObject?)
                ?? BJPrivateXCTest.leanSnapshot(of: self.app).map({ $0 as AnyObject }),
            self.preparedForEvent(self.app, snapshot: appSnapshot)
        else { return throughXCUITest() }
        let delivery: TapDelivery = route.tap(x: pointX, y: pointY, taps: taps, duration: duration)
        if case .outOfReach(let reason) = delivery {
            Self.logRoute("\(reason); tapping through XCUITest")
            return throughXCUITest()
        }
        return Self.result(of: delivery)
    }

    internal func gesture(backingElement: AnyObject, kind: String, scale: Double, radians: Double) -> TapResult {
        guard let backing = backingElement as? PositionPathBacking else {
            return .notFound
        }
        guard let element = self.liveElement(for: backing) else {
            return .stale
        }
        let actuate: () -> Void
        // Each attempt is marked on its own, so the opt-in retry below never puts two touches inside
        // one verdict; the reply reports the last attempt (BE-0462).
        switch kind {
        case "pinch":
            // velocity sign must match the scale direction (zoom in vs out) or XCUITest rejects it.
            actuate = { synthesize { element.pinch(withScale: CGFloat(scale), velocity: scale >= 1 ? 1 : -1) } }

        case "rotate":
            actuate = { synthesize { element.rotate(CGFloat(radians), withVelocity: 1) } }

        default:
            return .notFound
        }
        // XCUITest occasionally synthesizes a two-finger gesture the Simulator drops before the app's
        // recognizer fires, leaving no effect and a red `expect`. Re-issuing helps only when a landing
        // is *observable*, because pinch and rotate are accumulating: re-applying one that already
        // landed zooms/rotates again. The single app-agnostic signal a landing left is the actuated
        // element's own value — and only an app that mirrors its gesture result there (as the showcase
        // GestureView does) exposes it; a plain image / map / scroll view does not. So the retry is
        // opt-in: a scenario whose target self-mirrors sets BAJUTSU_GESTURE_RETRY=1 in its launchEnv,
        // and the retry re-issues until `element.value` moves (nil = unreadable, never a landing). Without
        // the opt-in the gesture is actuated exactly once — the deterministic default for an arbitrary
        // app, where re-applying an accumulating gesture a drop-dependent number of times would make
        // the magnitude non-deterministic (prime directive 2).
        if RunnerServer.forwardedLaunchEnvironment["BAJUTSU_GESTURE_RETRY"] == "1" {
            actuateUntilStateChanges(
                maxAttempts: Self.maxGestureAttempts,
                signature: { element.value as? String },
                actuate: actuate
            )
        } else {
            actuate()
        }
        return .ok
    }

    internal func swipe(fromX: Double, fromY: Double, toX: Double, toY: Double) -> TapResult {
        synthesize {
            self.coordinate(fromX, fromY).press(
                forDuration: Self.swipePressDuration,
                thenDragTo: self.coordinate(toX, toY)
            )
        }
        return .ok
    }

    internal func scroll(fromX: Double, fromY: Double, toX: Double, toY: Double) -> TapResult {
        // Unlike `swipe` (a plain press-and-drag traversed at `.default`, which lifts with residual
        // velocity so iOS flings the scroll view onward), traverse slowly enough that the content
        // stops where the gesture ended. The content still falls ~10 points short of the request —
        // the pan recognizer's slop, which the driver conformance suite's realized-travel tolerance
        // names rather than the gesture compensating for one device's constant.
        synthesize {
            self.coordinate(fromX, fromY).press(
                forDuration: Self.scrollPressDuration,
                thenDragTo: self.coordinate(toX, toY),
                withVelocity: Self.scrollVelocity,
                // No hold: the only press overload that takes a velocity also requires a hold duration,
                // and every duration measured the same, so this spends none.
                thenHoldForDuration: 0
            )
        }
        return .ok
    }
}

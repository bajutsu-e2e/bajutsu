import BajutsuRunner
import XCTest

extension XcuitestElementProvider {
    /// XCUITest's hit point for `element` when `isReachable` would accept it (BE-0409), by the rule
    /// `HandleTapAim.decide` states.
    ///
    /// *snapshot* is the one `liveElement` already took. Occlusion is XCUITest's own `isHittable`:
    /// the hit point a snapshot computes alone does not hit-test, and measured on an iPhone 17 Pro
    /// Simulator it called a list row under the tab bar hittable where `isHittable` did not.
    internal func reachableHitPoint(_ element: XCUIElement, snapshot: any XCUIElementSnapshot) -> HandleTapAim {
        // Kept outside `decide`: the private read's own reason names the symbol an Xcode update broke.
        // The Objective-C out-parameter is typed `NSString`.
        // swiftlint:disable:next legacy_objc_type
        var failure: NSString?
        let aim: HandleTapAim = .decide(
            own: snapshot as AnyObject,
            resolved: { BJPrivateXCTest.resolvedSnapshot(of: element) as AnyObject? },
            centerInApp: { own in
                guard let frame = (own as? any XCUIElementSnapshot)?.frame else {
                    return false
                }
                return self.appFrame.contains(CGPoint(x: frame.midX, y: frame.midY))
            },
            isHittable: { element.isHittable },
            exists: { element.exists },
            inOwnFrame: { own, point in
                (own as? any XCUIElementSnapshot)?.frame.contains(CGPoint(x: point.x, y: point.y)) ?? false
            },
            hitPoint: { resolved in
                var point: CGPoint = .zero
                var hittable: ObjCBool = false
                guard BJPrivateXCTest.hitPoint(of: resolved, point: &point, hittable: &hittable, failure: &failure)
                else {
                    return nil
                }
                return (Double(point.x), Double(point.y))
            }
        )
        if case .unreadable(let reason) = aim {
            let why: String = failure.map { $0 as String } ?? reason
            let message: String =
                "bajutsu runner: no hit point for a hittable element (\(why)); tapping through XCUITest\n"
            FileHandle.standardError.write(Data(message.utf8))
        }
        return aim
    }

    /// A handle tap through a fast route, by the rule `routeSynthesizer` states.
    ///
    /// The order is
    /// `public`'s: `isReachable`'s refusal first, then what `tap()` does before it synthesizes.
    internal func fastTap(
        _ backing: PositionPathBacking,
        route: TapSynthesizing,
        taps: Int,
        duration: TimeInterval
    ) -> FastTapOutcome {
        guard let (element, snapshot) = self.liveElementWithSnapshot(for: backing) else {
            return .done(.stale)
        }
        let pointX: Double
        let pointY: Double
        switch self.reachableHitPoint(element, snapshot: snapshot) {
        case .unreachable:
            return .done(.notHittable)

        case .gone:
            return .done(.stale)

        case .unreadable:
            return .throughXCUITest

        // swift-format wants one `let` per binding, which this rule forbids.
        // swiftlint:disable:next pattern_matching_keywords
        case .at(let aimX, let aimY):
            (pointX, pointY) = (aimX, aimY)
        }
        BJPrivateXCTest.waitForIdleBeforeEvent(of: self.app)
        // `isHittable` above resolved the element against the app's whole tree; that snapshot knows
        // the element's ancestors, which `element.snapshot()` does not, so an alert the element sits in
        // is not taken for one over it.
        guard let resolved = BJPrivateXCTest.resolvedSnapshot(of: element) as AnyObject?,
            self.preparedForEvent(element, snapshot: resolved)
        else { return .throughXCUITest }
        switch route.tap(x: pointX, y: pointY, taps: taps, duration: duration) {
        case .delivered:
            return .done(.ok)

        case .failed:
            return .done(.stale)

        case .outOfReach(let reason):
            Self.logRoute("\(reason); tapping through XCUITest")
            return .throughXCUITest
        }
    }
}

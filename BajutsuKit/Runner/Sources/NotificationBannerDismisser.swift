import BajutsuRunner
import Foundation
import XCTest

/// Clears a notification banner that interrupts the runner (BE-0416).
internal enum NotificationBannerDismisser {
    /// How far above the banner's own top edge the swipe ends.
    ///
    /// Measured sufficient on iOS 26.5;
    /// the gesture only has to carry the banner into its dismissal, not off the screen.
    private static let bannerSwipeTravel: CGFloat = 20

    /// The highest point the swipe may end at.
    ///
    /// SpringBoard claims a drag that starts or ends within
    /// a few points of the top edge as its own notification-shade gesture, which would pull the
    /// shade down instead of dismissing the banner.
    private static let bannerSwipeTopMargin: CGFloat = 8

    /// How long the gesture presses before it starts travelling.
    ///
    /// Half the `swipe` path's own 0.1s, so the drag reads as a dismissal rather than a long press. It
    /// is not what makes the gesture a flick: `press(forDuration:thenDragTo:)` takes no velocity, so
    /// the traversal runs at XCUITest's `.default` speed either way. The knob that would change that is
    /// `withVelocity:`, which `scroll` passes precisely because it is "the whole of what makes the
    /// gesture non-inertial" (`XcuitestElementProvider.scrollVelocity`, BE-0400).
    private static let bannerSwipePressDuration: TimeInterval = 0.05

    /// How long the banner may take to finish sliding in before the swipe is abandoned.
    ///
    /// The slide-in is a fraction of a second; this only bounds a banner that never comes to rest.
    private static let bannerSettleTimeout: TimeInterval = 2

    /// The pause between settle reads.
    ///
    /// Each read is an `exists` → `frame` pair that a banner
    /// vanishing in between turns into a recorded UI automation failure, so an unpaced poll would
    /// take that race once per ~64ms query pair, about 30 times in `bannerSettleTimeout`. Paced, it
    /// takes it at most ~20 times on any host, and the usual fraction-of-a-second slide-in settles in
    /// a handful. Two equal reads 0.1s apart are also firmer evidence the banner has stopped moving
    /// than two taken back to back.
    private static let bannerSettlePollInterval: TimeInterval = 0.1

    /// The line past which a clearance after a real swipe counts as the banner's own auto-dismissal.
    ///
    /// Not a deadline: such a clearance is logged rather than credited to the swipe. It keeps the
    /// confirmation window the swipe had before #2156.
    private static let bannerSwipeClearanceWindow: TimeInterval = 2

    /// How long clearance is re-checked before the monitor declines.
    ///
    /// Deadlines, not sample counts: a fixed count of SpringBoard queries scales with host speed, so it
    /// can decide "unconfirmed" for a swipe that actually landed on a slow host, or block a fast one
    /// for far longer than the ~32ms per query measured while sizing this. A deadline instead gives the
    /// dismissal the same real time on every host, while each poll is still a real SpringBoard query
    /// rather than a sleep (determinism first). Sized to outlast a temporary banner's own display time,
    /// so declining after a clearance wait — fatal to the runner, see `swipeAway` — is reached only by
    /// a banner that will not leave by itself. The worst case per interruption, settle
    /// (`bannerSettleTimeout`, 2s) plus clearance (10s), is about 12s, well inside the 30s actuation
    /// window (`_ACTUATION_TIMEOUT_SECONDS` in `bajutsu/common/drivers/xcuitest/_functions.py`).
    private static let bannerClearanceTimeout: TimeInterval = 10

    /// Clear an interrupting notification banner with an upward swipe, and report whether it went.
    ///
    /// A swipe, not a tap: the banner's one button opens the notification's own app, which would
    /// navigate the run away from the scenario under test. The gesture is anchored to the banner's
    /// measured frame rather than a fixed screen coordinate, so it holds across device sizes, and it
    /// ends just above that frame rather than past the screen's edge, where the drag would become
    /// SpringBoard's own top-edge gesture instead. That frame is read only once the banner has
    /// settled: XCUITest can flag the banner while it is still sliding in from above the screen, and
    /// a frame read then puts the swipe's start off-screen and its end *below* it — a downward drag
    /// that cannot dismiss anything (issue #2156, measured on iOS 26.5 at a frame centred at y=-78.7).
    ///
    /// Returning `true` claims the interruption, and XCUITest re-invokes a monitor that claimed one
    /// it did not actually clear — the same unbounded reinvocation loop BE-0399 measured for an
    /// alert (above), reproduced for a banner while measuring BE-0416 by capping a throwaway test
    /// monitor at six invocations rather than letting it run to the failure BE-0399 hit. So the
    /// clearance is *confirmed* before claiming it.
    ///
    /// Declining is the last resort, not the fallback: XCUITest's own handler does not clear a
    /// banner. Measured on iOS 26.5, it ignores a non-alert element, and every lookup it makes of the
    /// banner by its `BannerNotification` type misses ("Automation type mismatch": the snapshot
    /// classifies the banner as `Other`) and records a UI automation failure; those failures then
    /// preempted the interrupted `swipe` and ended the test case, losing the runner (#2156). So an
    /// unconfirmed swipe keeps waiting for the banner's own auto-dismissal, which clears it as surely
    /// as the swipe would, and declines only if the banner outlasts that too — or if the identifier
    /// query cannot see the banner at all, where its absence would prove nothing (below).
    ///
    /// Either outcome still needs to be *legible*, or it reproduces in miniature the invisibility
    /// this whole mechanism exists to end: nothing calls `recordDeclined` for a banner (that path
    /// classifies as an `UndeclaredInterruption` and would fail the step, the outcome BE-0416 removes
    /// for a banner), so an unconfirmed swipe is logged instead — observable without failing the step.
    internal static func swipeAway() -> Bool {
        let springboard: XCUIApplication = .init(bundleIdentifier: springboardBundleID)
        let remaining: XCUIElementQuery = springboard.descendants(matching: .any)
            .matching(identifier: notificationBannerIdentifier)
        // Every later check reads the banner's absence from this query as its clearance, which holds
        // only once the query has seen the banner. A query that cannot resolve it here may simply be
        // missing a banner still on screen, and claiming that is the reinvocation loop above — so
        // decline rather than claim an interruption nothing here can confirm.
        let current: XCUIElement = remaining.firstMatch
        guard current.exists else {
            logBanner(
                "the identifier query could not see the interrupting banner — declining to XCUITest's own handler"
            )
            return false
        }
        // Read before the swipe: once the banner is gone its label resolves to empty, and the label
        // is the only thing that identifies the dismissal in the run's report.
        let label: String = current.label
        guard let frame = settledFrame(of: remaining.firstMatch) else {
            return awaitBannerClearance(
                remaining,
                label: label,
                swiped: false,
                unconfirmed: "the banner never settled on screen"
            )
        }
        // The outcome itself, not only its proxy: a settled frame implies an upward swipe of at least
        // `bannerSwipeTravel` for the banner shapes measured, but the top-margin clamp can still
        // shorten or invert it for others. The same rule the step loop's proactive sweep applies
        // (`notification_banner_swipe_points`), so the two cannot drift.
        let endY: CGFloat = max(bannerSwipeTopMargin, frame.minY - bannerSwipeTravel)
        guard frame.midY - endY >= bannerSwipeTravel else {
            return awaitBannerClearance(
                remaining,
                label: label,
                swiped: false,
                unconfirmed: "the settled frame left the swipe shorter than \(bannerSwipeTravel) points"
            )
        }
        let origin: XCUICoordinate = springboard.coordinate(withNormalizedOffset: .zero)
        let from: XCUICoordinate = origin.withOffset(CGVector(dx: frame.midX, dy: frame.midY))
        let end: XCUICoordinate = origin.withOffset(CGVector(dx: frame.midX, dy: endY))
        // Re-checked immediately before the gesture, mirroring the alert branch's own `button.exists`
        // guard above: the banner can lose the race with its own auto-dismissal between the frame
        // read and this press, and a flick delivered at its former screen position would then land on
        // whatever the application under test draws there instead — a gesture the scenario never
        // asked for. A banner already gone is cleared, so it is confirmed rather than declined.
        guard remaining.firstMatch.exists else {
            return awaitBannerClearance(
                remaining,
                label: label,
                swiped: false,
                unconfirmed: "the banner disappeared before the swipe"
            )
        }
        let swipe: (value: Void, id: String) = SynthesisLedger.shared.mark(actuation: false) {
            from.press(forDuration: bannerSwipePressDuration, thenDragTo: end)
        }
        return awaitBannerClearance(
            remaining,
            label: label,
            swiped: true,
            unconfirmed: "the swipe did not clear the banner",
            synthesisId: swipe.id
        )
    }

    /// The banner's settled, fully on-screen frame, or `nil`.
    ///
    /// `nil` if it never stops moving there (or disappears) within `bannerSettleTimeout`. Two
    /// consecutive reads agreeing within a point mark the end of the slide-in animation; a top edge at
    /// or below the screen's own rules out a banner that is still partly above it.
    ///
    /// Read through the type-agnostic identifier query rather than the typed interrupting element.
    /// The lookups seen missing in #2156 were XCUITest's own, by the banner's `BannerNotification`
    /// type, after the monitor declined; the monitor's typed reads did resolve there. The identifier
    /// query is what the banner is matched on in the first place, so the monitor's reads stay off
    /// the type that iOS 26.5 misclassifies.
    private static func settledFrame(of banner: XCUIElement) -> CGRect? {
        var previous: CGRect?
        let deadline: Date = .init().addingTimeInterval(bannerSettleTimeout)
        repeat {
            // `exists` first: reading `frame` of a vanished element records a UI automation failure.
            // Two separate resolutions, so this narrows that race rather than closing it; the paced
            // poll below bounds how many times the race is taken.
            guard banner.exists else {
                return nil
            }
            let frame: CGRect = banner.frame
            // Within a point rather than exact `CGRect` equality: a frame that jitters by a fraction
            // of a point would otherwise never count as settled, and the gesture depends only on
            // `minY` and `height`.
            if let previous, frame.height > 0, frame.minY >= 0,
                abs(frame.minY - previous.minY) < 1, abs(frame.height - previous.height) < 1
            {
                return frame
            }
            previous = frame
            Thread.sleep(forTimeInterval: bannerSettlePollInterval)
        } while Date() < deadline
        return nil
    }

    /// Confirm the banner is gone and claim it, or decline.
    ///
    /// Declines once the banner has outlasted `bannerClearanceTimeout`. A cleared banner is still
    /// claimed when the swipe was skipped, or when it went only after `bannerSwipeClearanceWindow`,
    /// since it is cleared either way; both cases are logged so the path that cleared it stays
    /// observable.
    private static func awaitBannerClearance(
        _ remaining: XCUIElementQuery,
        label: String,
        swiped: Bool,
        unconfirmed reason: String,
        synthesisId: String? = nil
    ) -> Bool {
        let start: Date = .init()
        repeat {
            if !remaining.firstMatch.exists {
                let elapsed: TimeInterval = Date().timeIntervalSince(start)
                if !swiped || elapsed > bannerSwipeClearanceWindow {
                    logBanner("\(reason); it cleared on its own after \(String(format: "%.1f", elapsed))s")
                }
                // An empty label would put a blank event in the run's report; the clearance is
                // still real, so it is claimed and only logged.
                if label.isEmpty {
                    logBanner("cleared, but its label read empty, so the report records nothing")
                } else {
                    InterruptionPolicyStore.shared.recordBanner(
                        label,
                        synthesisIds: synthesisId.map { [$0] } ?? []
                    )
                }
                return true
            }
        } while Date().timeIntervalSince(start) < bannerClearanceTimeout
        logBanner("\(reason); still on screen after \(bannerClearanceTimeout)s — declining to XCUITest's own handler")
        return false
    }

    private static func logBanner(_ message: String) {
        FileHandle.standardError.write(
            Data("bajutsu runner: notification banner: \(message)\n".utf8)
        )
    }
}

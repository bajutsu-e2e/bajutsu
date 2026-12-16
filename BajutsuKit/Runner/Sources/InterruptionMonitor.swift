import BajutsuRunner
import XCTest

/// Answers the interruptions XCUITest hands the runner's monitor, by the scenario's own policy.
internal enum InterruptionMonitor {
    /// Answer *alert*, returning whether the interruption is claimed.
    internal static func answer(_ alert: XCUIElement) -> Bool {
        InterruptionMonitorActivity.runs += 1
        // Answered before the policy is consulted at all — in particular before the `governs`
        // guard, since neither branch below is right for a banner (see `isNotificationBanner`,
        // BE-0416): a governed run would record it as an undeclared interruption and fail a
        // passing step, an ungoverned one would leave XCUITest to wait it out.
        if isNotificationBanner(identifier: alert.identifier) {
            return NotificationBannerDismisser.swipeAway()
        }
        let policy: InterruptionPolicy = InterruptionPolicyStore.shared.policy
        guard policy.governs else {
            return false
        }
        let buttons: XCUIElementQuery = alert.buttons
        let labels: [String] = (0..<buttons.count).map { buttons.element(boundBy: $0).label }
        // The title joins the matched labels as a marker, so a prompt sharing another's buttons
        // (Local Network and notifications) is told apart the way the Python guard tells it.
        let title: String = alert.label
        let matched: [String] = title.isEmpty ? labels : labels + [alertTitleMarker(title)]
        guard let rule = policy.rule(for: matched, surface: .native) else {
            // A `labels` carrying no real button text is the same benign race `button.exists`
            // guards below: the alert lost the race with its own dismissal between XCUITest
            // flagging the interruption and this query — `buttons.count` can already reflect
            // the vanished alert while each individual `.label` resolves to `""`, so this
            // checks every element rather than the array's emptiness alone. Recording it would
            // fail an otherwise-passing step over nothing, naming no buttons at all (BE-0406
            // Unit 2b).
            if labels.contains(where: { !$0.isEmpty }) {
                InterruptionPolicyStore.shared.recordDeclined(labels)
            }
            return false
        }
        let label: String = rule.tap
        guard let ordinal = labels.firstIndex(of: label) else {
            return false
        }
        let button: XCUIElement = buttons.element(boundBy: ordinal)
        guard button.exists else {
            return false
        }
        // Marked as the monitor's own touch, never the interrupted request's (BE-0462).
        let press: (value: Void, id: String) = SynthesisLedger.shared.mark(actuation: false) { button.tap() }
        // Recorded so the driver can report this as an `AlertEvent`: a prompt answered here
        // being missing from the report is the failure this mechanism exists to end. The store
        // records only a showing's first press, so a showing a resolving read already answered
        // is not reported twice (BE-0461 Unit 2) — the press itself always happens.
        InterruptionPolicyStore.shared.recordMonitorPress(rule, alert: matched, synthesisId: press.id)
        return true
    }
}

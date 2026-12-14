import BajutsuRunner
import XCTest

extension XcuitestElementProvider {
    internal func querySystemAlertButtons() -> [ElementSnapshot] {
        // Read the buttons of whatever SpringBoard alert is up, in order; empty when no alert is
        // present, which the Python driver polls against the step's timeout. `alerts.buttons.count`
        // alone is already a full SpringBoard query, paid on every poll regardless of whether one is
        // up — the overwhelmingly common case. `firstMatch.exists` answers the same "is one up at
        // all" question and short-circuits on the first match rather than counting every button
        // (BE-0407 Unit 13), so it never runs the enumeration below for nothing. A permission prompt
        // has a couple of buttons, so reading each one's label/frame directly (rather than one
        // whole-tree snapshot) is cheap, and the ordinal is the tappable backing.
        guard self.springboard.alerts.firstMatch.exists else {
            return []
        }
        let buttons: XCUIElementQuery = self.springboard.alerts.buttons
        let count: Int = buttons.count
        let snapshots: [ElementSnapshot] = (0..<count).map { ordinal in
            let button: XCUIElement = buttons.element(boundBy: ordinal)
            return ElementSnapshot(
                identifier: nil,
                label: nonEmpty(button.label),
                value: nil,
                traits: ["button"],  // base.Trait.BUTTON
                frame: frameTuple(button.frame),
                backingElement: SystemAlertButtonBacking(ordinal: ordinal)
            )
        }
        // One untappable entry per alert carrying its title, so the driver can tell apart prompts
        // whose buttons match (Local Network and notifications). The driver keeps it out of every
        // button list by this identifier.
        let alerts: XCUIElementQuery = self.springboard.alerts
        let titles: [ElementSnapshot] = (0..<alerts.count).compactMap { index -> ElementSnapshot? in
            let alert: XCUIElement = alerts.element(boundBy: index)
            guard let title = nonEmpty(alert.label) else {
                return nil
            }
            return ElementSnapshot(
                identifier: systemAlertTitleIdentifier,
                label: title,
                value: nil,
                traits: [],
                frame: frameTuple(alert.frame),
                backingElement: SystemAlertTitleBacking()
            )
        }
        return snapshots + titles
    }

    internal func tapSystemAlertButton(backingElement: AnyObject) -> TapResult {
        guard let backing = backingElement as? SystemAlertButtonBacking else {
            return .notFound
        }
        let button: XCUIElement = self.springboard.alerts.buttons.element(boundBy: backing.ordinal)
        // the alert dismissed itself between query and tap
        guard button.exists else {
            return .stale
        }
        synthesize { button.tap() }
        return .ok
    }

    internal func queryNotificationBanner() -> [ElementSnapshot] {
        // The identifier the interruption monitor already recognizes (`InterruptionPolicy.swift`),
        // matched against SpringBoard's whole tree rather than `alerts` — a banner is not an alert
        // element, so `querySystemAlertButtons`'s query never matches one. `firstMatch` alone is a
        // full SpringBoard query, so this pays exactly one round trip whether or not a banner is up.
        let banner: XCUIElement = self.springboard.descendants(matching: .any)
            .matching(identifier: notificationBannerIdentifier)
            .firstMatch
        guard banner.exists else {
            return []
        }
        return [
            ElementSnapshot(
                identifier: notificationBannerIdentifier,
                label: nonEmpty(banner.label),
                value: nil,
                traits: [],
                frame: frameTuple(banner.frame),
                backingElement: NotificationBannerBacking()
            )
        ]
    }
}

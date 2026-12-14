import Foundation

/// Which button to press on an out-of-process alert that interrupts an XCUITest interaction.
///
/// This is a *mechanism*, not a policy: every label in it is resolved on the Python side from the
/// scenario's own `systemAlertHandling.rules`. Only the rules this surface can actually meet are
/// sent — an alert raised inside the application's own process never interrupts an XCUITest
/// interaction, so its rules are dropped rather than matched here (BE-0406). What lives in Swift is
/// only the matching discipline: a rule wins when every one of its identifying labels is on the
/// alert exactly once. "Exactly once", not merely present, so an alert with two identically labelled
/// buttons never resolves to whichever matched first (determinism first).
///
/// `governs` is true for any scenario whose guard is on, independent of whether any rule survived
/// the drop above (BE-0406 Unit 2b): a real declaration filtered down to nothing this surface can
/// act on is not the same as no declaration at all, and only the latter — an absent guard — should
/// still leave a declined alert unreported.
///
/// It exists because XCUITest resolves an interrupting alert *before* it synthesizes any element
/// interaction, and with no monitor registered it falls back to its own default handler, which taps
/// the alert's **default** button — granting a permission the scenario may have refused, invisibly.
/// A monitor that declines to act cannot replace that handler: XCUITest verifies the alert is gone
/// and, finding it still up, re-invokes the monitor on the very next interaction, which in a
/// resident runner is an unbounded loop. So the monitor has to actually answer, and this is what
/// tells it how — and when it cannot, `governs` is what tells the caller whether that decline is
/// worth reporting.
public struct InterruptionPolicy: Sendable, Equatable {
    /// The rules, in the order to try them.
    public let rules: [InterruptionRule]
    /// Whether the scenario's guard is on, so a declined alert is reported.
    public let governs: Bool
    /// The pacing of resolving reads.
    public let pacing: AlertPacing

    /// Creates a policy; the defaults describe no declaration at all.
    public init(rules: [InterruptionRule] = [], governs: Bool = false, pacing: AlertPacing = .init()) {
        self.rules = rules
        self.governs = governs
        self.pacing = pacing
    }

    /// The first rule on *surface* that *labels* identify, in the order the rules arrived.
    ///
    /// The order is the Python side's (`tree_dedup_rules` puts a nested shape's wider sibling
    /// first), so nothing here reorders.
    public func rule(for labels: [String], surface: AlertSurface) -> InterruptionRule? {
        self.rules.first { $0.surface == surface && $0.matches(labels) }
    }

    /// The label to tap on an alert offering `buttons`, or nil when no rule identifies it.
    ///
    /// Nil is the signal to decline the interruption rather than guess. Declining hands the alert
    /// back to XCUITest's default handler — no worse than before for a prompt no scenario
    /// described, and never a loop, because that handler does clear the alert. Since BE-0406 Unit 2b
    /// there is no built-in fallback here: an alert no rule identifies is always declined, and
    /// `governs` decides only whether that decline gets recorded.
    ///
    /// `buttons` may carry the alert's title marker (`alertTitleMarker`) beside its buttons, which a
    /// rule identifies or excludes like any other label.
    ///
    /// Only `native` rules answer here: an in-tree prompt never interrupts an XCUITest interaction,
    /// so matching its rule against a SpringBoard alert could only mistake one prompt for another.
    public func label(for buttons: [String]) -> String? {
        self.rule(for: buttons, surface: .native)?.tap
    }
}

/// The prefix of the entry an alert's title adds to the labels a rule matches against.
///
/// Mirrors `bajutsu.common.scenario.system_alerts.TITLE_MARKER`; the two must stay byte-identical,
/// since the Python side resolves the rules and this side matches them.
public var alertTitleMarkerPrefix: String { "title: " }

/// The label-like entry an alert's title contributes: the title reduced to Apple's own template.
///
/// A title names the app, so every “…”-quoted span becomes “%@”, which is how the shipped strings
/// spell the placeholder. Mirrors `alert_title_marker` on the Python side.
public func alertTitleMarker(_ title: String) -> String {
    alertTitleMarkerPrefix
        + title.replacingOccurrences(
            of: "“[^”]*”",
            with: "“%@”",
            options: .regularExpression
        )
}

/// The identifier `querySystemAlertButtons` gives the untappable entry carrying an alert's title,
/// which every reader keeps out of the button list (the Python driver's `_ALERT_TITLE_ID`).
public var systemAlertTitleIdentifier: String { "bajutsu.systemAlert.title" }

/// The identifier SpringBoard gives a foreground notification banner (BE-0416 Unit 1).
///
/// Measured on iOS 26.5: the banner is a SpringBoard element carrying this identifier, with the
/// notification's own text as its label and a single descendant button — `ShortLook.Platter.Content
/// .Seamless` — whose label is that same text. That button is the *open the notification's app*
/// affordance, so nothing here may tap it; a banner is cleared by an upward swipe instead.
public var notificationBannerIdentifier: String { "NotificationShortLookView" }

/// Whether an interrupting element is a foreground notification banner rather than an alert.
///
/// Kept beside the policy, and matched on the identifier alone, because the two facts that would
/// otherwise distinguish a banner are both unusable: its element type is an undocumented raw value,
/// and its only button's label is the notification's own text, which varies per notification and per
/// locale.
///
/// The distinction matters twice over. A banner reaching `InterruptionPolicy.label(for:)` can never
/// match a rule — the scenario declares prompts by button label, and a banner has no such button —
/// so before this existed a governed run recorded it as an *undeclared interruption* and failed an
/// otherwise-passing step, naming the notification's body text as a button it had expected to find
/// (BE-0416 Unit 1, measured). And a banner is the one interruption XCUITest's own default handler
/// cannot press a button on. When Unit 1 measured it, the handler waited the banner out instead,
/// which is why an interrupted interaction with an auto-dismissing banner cost ~9s against ~0.6s
/// undisturbed. A persistent-style banner never auto-dismisses; Unit 1 measured XCUITest clearing
/// that one by some other means, in ~3.5s — so the wait-it-out account, and the ~9s it explains,
/// held for the auto-dismissing case.
///
/// That hand-off is no longer benign on iOS 26.5 (#2156): the handler ignores the banner as a
/// non-alert element, and each lookup it makes of the banner by type misses and records a UI
/// automation failure, which can preempt the interrupted interaction and end the test case. So the
/// monitor's banner branch declines to XCUITest only as a last resort; see
/// `NotificationBannerDismisser.swipeAway`.
public func isNotificationBanner(identifier: String) -> Bool {
    identifier == notificationBannerIdentifier
}

/// SpringBoard's own bundle identifier, shared by every site that opens an `XCUIApplication` handle
/// onto it — the system-alert query, the banner query, and the banner's own dismiss swipe.
public var springboardBundleID: String { "com.apple.springboard" }

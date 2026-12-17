import Foundation

/// Resolves the alert the policy names where the orchestrator reads the screen.
///
/// It runs inside the request
/// rather than on a clock of its own (BE-0461 Unit 2). Nothing records between two requests: every
/// record arises inside one, and the reply drains it.
///
/// Runs on the main thread inside one serialized operation, like every other XCUITest call.
internal struct AlertResolver {
    internal let provider: ElementProviding
    internal let store: InterruptionPolicyStore
    /// Where the provider marks each press it synthesizes (BE-0462).
    ///
    /// A press here is answered in the
    /// records, never as the request's own touch, so it is collected apart from the request.
    internal var ledger: SynthesisLedger = .shared

    internal func run(mode: AlertResolutionMode, forceCheck: Bool) -> AlertResolutionOutcome {
        let policy: InterruptionPolicy = self.store.policy
        var outcome = AlertResolutionOutcome(elements: [])
        var checkedThisRequest: Bool = false
        if mode == .full, self.store.claimSpringboardCheck(force: forceCheck) {
            checkedThisRequest = true
            outcome.springboardChecked = self.resolveSpringboard(policy, &outcome)
        }
        outcome.elements = self.provider.queryElements()
        self.resolveInTree(policy, checkedThisRequest: checkedThisRequest, &outcome)
        return outcome
    }

    /// Step 1: answer the SpringBoard alert a native rule names.
    ///
    /// Returns whether the check found no
    /// alert at all.
    private func resolveSpringboard(
        _ policy: InterruptionPolicy,
        _ outcome: inout AlertResolutionOutcome
    ) -> Bool {
        let alert = SpringboardAlert(self.provider.querySystemAlertButtons())
        if alert.buttons.isEmpty {
            self.store.rearmNative()
            return true
        }
        let labels: [String] = alert.buttons.map { $0.label ?? "" }
        // The alert lost the race with its own dismissal between the existence check and the label
        // reads — the same benign race the monitor guards (`InterruptionMonitor.swift`). Nothing to answer,
        // and no evidence the screen is clear either.
        guard labels.contains(where: { !$0.isEmpty }) else {
            return false
        }
        // Every title joins as a marker, as the Python probe adds them: with two alerts up, dropping
        // one title could let a rule its marker excludes (notifications vs. Local Network) match
        // their shared buttons.
        let matched: [String] = labels + alert.titles.map(alertTitleMarker)
        guard let rule = policy.rule(for: matched, surface: .native) else {
            self.store.rearmNative()
            if policy.governs {
                self.store.recordUnidentified(labels)
            }
            return false
        }
        self.store.rearmNative(keeping: rule)
        if self.press(rule, on: alert, labels: labels, matched: matched) == .withheld {
            outcome.withheld = true
        }
        return false
    }

    /// `POST /systemAlert/resolve` (BE-0461 Unit 3).
    ///
    /// Applies the policy to the SpringBoard alert a
    /// `handleSystemAlert` step judged not to be its own, but only while that alert still offers
    /// exactly the buttons the step read (*expected*). The step's own alert, arriving in place of the
    /// one it judged, is then never answered by policy.
    ///
    /// Shares step 1's per-showing key and pacing memo, so a showing step 1 or the monitor already
    /// answered is re-pressed only after the re-tap delay and up to the ceiling.
    internal func resolveSystemAlert(expecting expected: [String]) -> SystemAlertResolution {
        let policy: InterruptionPolicy = self.store.policy
        let alert = SpringboardAlert(self.provider.querySystemAlertButtons())
        if alert.buttons.isEmpty {
            self.store.rearmNative()
            return .absent
        }
        let labels: [String] = alert.buttons.map { $0.label ?? "" }
        // A multiset comparison over the labelled buttons, the ones the driver's read reports: a
        // label offered twice is a different alert from one offering it once. An all-empty read (the
        // alert racing its own dismissal) never equals what the step saw.
        let named: [String] = labels.filter { !$0.isEmpty }
        guard !named.isEmpty, named.sorted() == expected.sorted() else {
            return .changed
        }
        let matched: [String] = labels + alert.titles.map(alertTitleMarker)
        guard let rule = policy.rule(for: matched, surface: .native) else {
            self.store.rearmNative()
            if policy.governs {
                self.store.recordUnidentified(labels)
            }
            return .unidentified
        }
        self.store.rearmNative(keeping: rule)
        // Anything but a landed press reads as `pending`, so the step never mistakes a withheld,
        // given-up, or refused call for an answer.
        return self.press(rule, on: alert, labels: labels, matched: matched) == .pressed
            ? .answered : .pending
    }

    /// Press *rule*'s button on *alert* if the pacing memo lets it, recording the outcome in the memo.
    private func press(
        _ rule: InterruptionRule,
        on alert: SpringboardAlert,
        labels: [String],
        matched: [String]
    ) -> PressOutcome {
        switch self.store.decide(rule) {
        case .press:
            // The tap label must be on the alert exactly once, like every identifying label: two
            // would leave the press to whichever matched first.
            guard labels.filter({ $0 == rule.tap }).count == 1,
                let ordinal = labels.firstIndex(of: rule.tap)
            else {
                self.store.giveUp(rule)
                return .notPressed
            }
            let (result, synthesisId) = self.ledger.collect {
                self.provider.tapSystemAlertButton(backingElement: alert.buttons[ordinal].backingElement)
            }
            if result == .ok {
                self.store.notePress(rule, alert: matched, signature: [], synthesisId: synthesisId)
                return .pressed
            }
            self.store.noteFailedPress(rule)
            return .notPressed

        case .withhold:
            return .withheld

        case .stop:
            return .notPressed
        }
    }

    /// Step 3: answer the in-tree prompt the first matching `inTree` rule names, then re-read.
    ///
    /// It taps only after re-checking SpringBoard: an XCUITest tap made while a SpringBoard alert is
    /// up would let the monitor answer that alert first, the order today's Python gate enforces.
    private func resolveInTree(
        _ policy: InterruptionPolicy,
        checkedThisRequest: Bool,
        _ outcome: inout AlertResolutionOutcome
    ) {
        defer {
            let labels: [String] = self.treeButtons(outcome.elements).map(\.label)
            let armed: [InterruptionRule] = policy.rules.filter { rule in
                rule.surface == .inTree && rule.matches(labels)
            }
            self.store.rearmInTree(armed: Set(armed.map(\.tap)))
        }
        let buttons: [(label: String, element: ElementSnapshot)] = self.treeButtons(outcome.elements)
        let labels: [String] = buttons.map(\.label)
        guard let rule = policy.rule(for: labels, surface: .inTree) else {
            return
        }
        let targets: [(label: String, element: ElementSnapshot)] = buttons.filter { $0.label == rule.tap }
        // Two buttons carrying the tap label would leave the press to whichever matched first, so
        // this read presses neither. Unlike a SpringBoard alert's, an in-tree screen with a passing
        // duplicate (a fading sheet over its replacement) usually settles, so it gives up nothing —
        // as the Python gate's own in-tree pass skips just that poll.
        guard targets.count == 1 else {
            return
        }
        let signature: [TreeSignatureEntry] = outcome.elements.map { element in
            TreeSignatureEntry(label: element.label, identifier: element.identifier)
        }
        switch self.store.decide(rule, signature: signature) {
        case .withhold:
            outcome.withheld = true
            return

        case .stop:
            return

        case .press:
            break
        }
        // Counts toward the check's rate limit, except in a request whose own check just ran: that
        // one always re-checks, since the snapshot in between may have taken long enough for an
        // alert to arrive.
        guard self.store.claimSpringboardCheck(force: checkedThisRequest) else {
            return
        }
        if !SpringboardAlert(self.provider.querySystemAlertButtons()).buttons.isEmpty {
            outcome.springboardChecked = false
            return
        }
        let (result, synthesisId) = self.ledger.collect {
            self.provider.tap(backingElement: targets[0].element.backingElement, taps: 1, duration: 0)
        }
        switch result {
        case .ok:
            self.store.notePress(rule, alert: rule.identify, signature: signature, synthesisId: synthesisId)
            self.store.actuationCompleted(result)
            outcome.elements = self.provider.queryElements()

        case .notHittable:
            self.store.noteNotHittable(rule)

        case .stale, .notFound, .valueNotFound:
            self.store.noteFailedPress(rule)
        }
    }

    /// The identifier-less, labelled buttons a rule matches against (`tree_buttons` in Python).
    private func treeButtons(_ elements: [ElementSnapshot]) -> [(label: String, element: ElementSnapshot)] {
        elements.compactMap { element in
            guard let label = element.label, !label.isEmpty,
                element.identifier?.isEmpty ?? true,
                element.traits.contains("button")  // base.Trait.BUTTON
            else { return nil }
            return (label, element)
        }
    }
}

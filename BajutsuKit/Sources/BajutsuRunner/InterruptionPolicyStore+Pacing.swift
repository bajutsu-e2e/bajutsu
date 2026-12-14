import Foundation

extension InterruptionPolicyStore {
    /// Whether a resolving read may query SpringBoard now, claiming the slot when it may.
    ///
    /// *force* skips the rate limit — the recovery read after a refused actuation or a failed check
    /// (BE-0461 Unit 5), and the in-tree re-check in a request whose own check just ran.
    internal func claimSpringboardCheck(force: Bool) -> Bool {
        self.lock.lock()
        defer { self.lock.unlock() }
        let instant: TimeInterval = self.now()
        if !force, let last = self.lastSpringboardCheck, instant - last < self.storedPolicy.pacing.pollInterval {
            return false
        }
        self.lastSpringboardCheck = instant
        return true
    }

    /// `decide(_:signature:)` for a press that has no screen to compare.
    internal func decide(_ rule: InterruptionRule) -> PressDecision {
        self.decide(rule, signature: [])
    }

    /// What the memo lets a resolving read do with *rule*'s showing.
    ///
    /// Records *gave up* the first time
    /// the ceiling stops it.
    ///
    /// *signature* is the in-tree screen the read sees. Past the re-tap delay, a label that still
    /// matches on a changed screen is an application button the sheet was covering, so the showing
    /// is declined for good and records no *gave up*.
    internal func decide(_ rule: InterruptionRule, signature: [TreeSignatureEntry]) -> PressDecision {
        self.lock.lock()
        defer { self.lock.unlock() }
        let key = ShowingKey.of(rule)
        guard var memo = self.memos[key] else {
            return .press
        }
        if memo.declined || memo.gaveUp {
            return .stop
        }
        if let last = memo.lastPress, self.now() - last < self.storedPolicy.pacing.retapDelay {
            return .withhold
        }
        if memo.lastPress != nil, !memo.signature.isEmpty, !signature.isEmpty, memo.signature != signature {
            memo.declined = true
            self.memos[key] = memo
            return .stop
        }
        if memo.taps >= self.storedPolicy.pacing.maxTaps {
            self.giveUpLocked(&memo)
            self.memos[key] = memo
            return .stop
        }
        return .press
    }

    /// A resolving read pressed *rule*'s button: records *answered* on the showing's first press.
    internal func notePress(
        _ rule: InterruptionRule,
        alert: [String],
        signature: [TreeSignatureEntry],
        synthesisId: String?
    ) {
        self.lock.lock()
        defer { self.lock.unlock() }
        self.notePressLocked(
            ShowingKey.of(rule),
            rule: rule,
            alert: alert,
            signature: signature,
            synthesisId: synthesisId
        )
    }

    /// A resolving read tried to press *rule*'s button and the press did not happen.
    ///
    /// The button was
    /// gone or refused. It counts toward the tap ceiling, so a press that keeps failing ends in
    /// *gave up* rather than being retried for the rest of the wait; it records no *answered*.
    internal func noteFailedPress(_ rule: InterruptionRule) {
        self.lock.lock()
        defer { self.lock.unlock() }
        let key = ShowingKey.of(rule)
        var memo: ShowingMemo = self.memos[key] ?? ShowingMemo(rule: rule)
        memo.taps += 1
        memo.lastPress = self.now()
        self.memos[key] = memo
    }

    /// *rule*'s showing cannot be pressed at all (its button is not on screen exactly once), so it
    /// records *gave up* now instead of guessing which match to press.
    internal func giveUp(_ rule: InterruptionRule) {
        self.lock.lock()
        defer { self.lock.unlock() }
        let key = ShowingKey.of(rule)
        var memo: ShowingMemo = self.memos[key] ?? ShowingMemo(rule: rule)
        self.giveUpLocked(&memo)
        self.memos[key] = memo
    }

    /// An in-tree button was present but not hittable (a scrim mid-animation).
    ///
    /// Past the give-up
    /// bound from the first such refusal, the showing records *gave up*.
    internal func noteNotHittable(_ rule: InterruptionRule) {
        self.lock.lock()
        defer { self.lock.unlock() }
        let key = ShowingKey.of(rule)
        var memo: ShowingMemo = self.memos[key] ?? ShowingMemo(rule: rule)
        let instant: TimeInterval = self.now()
        if let since = memo.notHittableSince {
            if instant - since >= self.storedPolicy.pacing.giveUp {
                self.giveUpLocked(&memo)
            }
        } else {
            memo.notHittableSince = instant
        }
        self.memos[key] = memo
    }

    /// Re-arms every native key: a check that finds no showing ends them all.
    internal func rearmNative() {
        self.rearmNative(keeping: nil)
    }

    /// Re-arms every native key but *kept*: a check that no longer finds a showing ends it.
    internal func rearmNative(keeping kept: InterruptionRule?) {
        self.lock.lock()
        defer { self.lock.unlock() }
        let keep: ShowingKey? = kept.map(ShowingKey.of)
        self.memos = self.memos.filter { $0.key.surface != .native || $0.key == keep }
    }

    /// Re-arms every in-tree key no rule matching the tree still taps (`_reset_tree_showing` in the
    /// Python gate): the showing is gone even when an application button carrying the same label
    /// stays, so the sheet returning over it is a new showing.
    internal func rearmInTree(armed labels: Set<String>) {
        self.lock.lock()
        defer { self.lock.unlock() }
        self.memos = self.memos.filter { $0.key.surface != .inTree || $0.key.name.allSatisfy(labels.contains) }
    }

    /// An actuation on the application has completed.
    ///
    /// XCUITest synthesizes one only once no alert
    /// blocks it, so every native showing pressed before it is gone, and a prompt that recurs before
    /// the next check (the paste prompt on every paste) is a new showing.
    ///
    /// A refused actuation synthesized nothing, so it re-arms nothing; neither does a press on a
    /// SpringBoard alert's own button, which never comes here, since XCUITest synthesizes that while
    /// the alert is still up. An in-tree key is never re-armed this way: an in-tree alert does not
    /// block synthesis.
    internal func actuationCompleted(_ result: TapResult) {
        switch result {
        case .ok, .valueNotFound:
            self.rearmNative()

        case .stale, .notFound, .notHittable:
            break
        }
    }

    /// Appends an *answered* entry and returns its index in the current records.
    @discardableResult
    internal func appendAnswered(
        _ label: String,
        alert: [String],
        surface: AlertSurface,
        synthesisIds: [String]
    ) -> Int {
        self.records.tapped.append(label)
        self.records.tappedAlerts.append(alert)
        self.records.tappedSurfaces.append(surface)
        self.records.tappedSynthesisIds.append(synthesisIds)
        return self.records.tapped.count - 1
    }

    internal func notePressLocked(
        _ key: ShowingKey,
        rule: InterruptionRule,
        alert: [String],
        signature: [TreeSignatureEntry],
        synthesisId: String?
    ) {
        var memo: ShowingMemo = self.memos[key] ?? ShowingMemo(rule: rule)
        let ids: [String] = synthesisId.map { [$0] } ?? []
        if !memo.answered {
            memo.answered = true
            let index: Int = self.appendAnswered(rule.tap, alert: alert, surface: rule.surface, synthesisIds: ids)
            memo.entry = (self.generation, index)
        } else if let entry = memo.entry, entry.generation == self.generation {
            self.records.tappedSynthesisIds[entry.index].append(contentsOf: ids)
        }
        memo.taps += 1
        memo.lastPress = self.now()
        memo.notHittableSince = nil
        if !signature.isEmpty {
            memo.signature = signature
        }
        self.memos[key] = memo
    }

    internal func giveUpLocked(_ memo: inout ShowingMemo) {
        guard !memo.gaveUp else {
            return
        }
        memo.gaveUp = true
        self.records.gaveUp.append(
            GaveUpRecord(identify: memo.rule.identify, surface: memo.rule.surface, tap: memo.rule.tap)
        )
    }
}

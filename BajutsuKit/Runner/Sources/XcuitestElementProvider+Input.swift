import BajutsuRunner
import XCTest

extension XcuitestElementProvider {
    // The `XCUIKeyboardKey` for each `press` name. `Enter` is `.return`, not `.enter` (the keypad's
    // Enter), and `Backspace` is `.delete`, the backspace `deleteText` types; `Delete` is the forward
    // delete.
    private static let pressKeys: [String: XCUIKeyboardKey] = [
        "Enter": .return,
        "Escape": .escape,
        "Tab": .tab,
        "Space": .space,
        "Backspace": .delete,
        "Delete": .forwardDelete,
        "ArrowUp": .upArrow,
        "ArrowDown": .downArrow,
        "ArrowLeft": .leftArrow,
        "ArrowRight": .rightArrow,
        "Home": .home,
        "End": .end,
        "PageUp": .pageUp,
        "PageDown": .pageDown,
    ]

    /// The most times `setPickerValue` re-reads the wheel before calling the value absent.
    ///
    /// A wheel
    /// decelerating through rows needs more than one look, and `settlesTo` spends two of these
    /// confirming the value holds, so the cap leaves room for a few passing rows before the run that
    /// counts. Each read is a real query, so this bounds observations rather than standing in for a
    /// sleep (BE-0356).
    private static let maxPickerValueSamples: Int = 5

    internal func typeText(_ text: String) -> TapResult {
        // BE-0407 Unit 15 proposed pasting via the system pasteboard instead of per-character
        // synthesis. An on-device run of `text_editing.yaml` (the scenario pairing `type` with
        // `copy`/`clipboard`) showed why not: `app.typeKey("v", modifierFlags: .command)` triggers
        // iOS's cross-app "Allow Paste" consent alert on *every* paste — "\"BajutsuRunnerUITests-
        // Runner\" would like to paste from \"Showcase SwiftUI\" — Do you want to allow this?" — which
        // blocks the main thread indefinitely with no button this runner's own interruption
        // monitor is registered to dismiss, timing out `POST /type` and crashing the runner. Reverted
        // to plain per-character synthesis; a paste route would need either a way to suppress or
        // auto-answer that consent alert, or confirmation it does not fire on some other iOS version,
        // before it can land.
        self.app.typeText(text)
        return .ok
    }

    internal func deleteText(count: Int) -> TapResult {
        // Type the delete key `count` times on the focused field; XCUITest maps `.delete` to a real
        // backspace, so this is agnostic to what the field held (BE-0265). The orchestrator focuses
        // the field first, so the deletes land in it.
        self.app.typeText(String(repeating: XCUIKeyboardKey.delete.rawValue, count: count))
        return .ok
    }

    internal func pressKey(_ key: String, count: Int) -> TapResult {
        // Typed on the app, like `deleteText`: the orchestrator taps a `press` step's `into` first,
        // so the key lands on whatever that left focused (BE-0527).
        guard let mapped = Self.pressKeys[key] else {
            return .notFound
        }
        self.app.typeText(String(repeating: mapped.rawValue, count: count))
        return .ok
    }

    internal func setPickerValue(backingElement: AnyObject, value: String) -> TapResult {
        guard let backing = backingElement as? PositionPathBacking else {
            return .notFound
        }
        guard let element = self.liveElement(for: backing) else {
            return .stale
        }
        // `liveElement(for:)` deliberately excludes `value` from its identity check, precisely because
        // a wheel legitimately changes value between the snapshot and the actuation — which is what
        // makes it safe to reuse here.
        // One window around the whole adjustment: XCUITest drives the wheel inside this one call,
        // so the drags it makes are not the runner's to mark one by one (BE-0462).
        synthesize { element.adjust(toPickerWheelValue: value) }
        // The call reports nothing: it returns Void, never throws, and a value it could not reach is
        // recorded as a soft XCTIssue that `RunnerUITest.continueAfterFailure` swallows (BE-0356). So
        // read the wheel back, bounded, and decide here — otherwise a wheel with no such row would
        // answer `ok` and the run would assert against whatever value it happened to stop on.
        let landed: Bool = settlesTo(
            value,
            maxSamples: Self.maxPickerValueSamples
        ) { element.value as? String }
        return landed ? .ok : .valueNotFound
    }
}

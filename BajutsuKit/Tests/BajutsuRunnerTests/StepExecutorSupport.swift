import Foundation

@testable import BajutsuRunner

/// A button element named *identifier* for the executor tests.
internal func stepElement(_ identifier: String) -> ElementSnapshot {
    let side: Double = 10
    return stepElement(identifier, frame: (0, 0, side, side))
}

internal func stepElement(_ identifier: String, frame: ElementFrame) -> ElementSnapshot {
    ElementSnapshot(
        identifier: identifier,
        label: nil,
        value: nil,
        traits: ["button"],
        frame: frame,
        backingElement: NSObject()
    )
}

internal func waitStep(_ mode: WaitSpec.Mode, _ identifier: String, timeoutMs: Int) -> ExecutorStep {
    .wait(WaitSpec(mode: mode, selector: SelectorSpec(id: [identifier]), timeoutMs: timeoutMs))
}

internal func waitStep(_ mode: WaitSpec.Mode, timeoutMs: Int) -> ExecutorStep {
    .wait(WaitSpec(mode: mode, selector: nil, timeoutMs: timeoutMs))
}

internal func tapStep(_ identifier: String) -> ExecutorStep {
    .tap(selector: SelectorSpec(id: [identifier]), taps: 1, duration: 0)
}

internal func directExecutor(_ provider: FakeElementProvider) -> StepExecutor {
    StepExecutor(actuators: .direct(provider))
}

import BajutsuRunner
import XCTest

// MARK: - Attribute normalization (shared by the snapshot walk and the tap-time re-check)

internal func nonEmpty(_ string: String) -> String? {
    string.isEmpty ? nil : string
}

internal func frameTuple(_ frame: CGRect) -> ElementFrame {
    (Double(frame.origin.x), Double(frame.origin.y), Double(frame.size.width), Double(frame.size.height))
}

internal func traitTokens(
    elementType: XCUIElement.ElementType,
    isEnabled: Bool,
    isSelected: Bool
) -> [String] {
    var out: [String] = [ElementTypeNames.token(for: elementType)]
    if !isEnabled { out.append("notEnabled") }  // base.Trait.NOT_ENABLED
    if isSelected { out.append("selected") }  // base.Trait.SELECTED
    return out
}

/// Marks *touch* as one synthesis in the process-wide ledger the interruption monitor also marks
/// into, so the host can verify the Simulator delivered it (BE-0462).
internal func synthesize(_ touch: () -> Void) {
    SynthesisLedger.shared.mark(touch)
}

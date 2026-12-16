import Foundation

/// Backs a SpringBoard alert button by its ordinal within `springboard.alerts.buttons` (BE-0316).
///
/// The out-of-process alert is not part of the app snapshot the `PositionPathBacking` walk records,
/// so its buttons address by ordinal instead: `querySystemAlertButtons` reads them in order, and
/// `tapSystemAlertButton` re-derives the same live element by that ordinal. A permission prompt
/// carries a fixed, small set of buttons, so the ordinal is stable between the query and the tap.
internal final class SystemAlertButtonBacking {
    internal let ordinal: Int

    internal init(ordinal: Int) { self.ordinal = ordinal }

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}

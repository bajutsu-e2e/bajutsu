import Foundation

/// UIKit's navigation bar back button, on the iOS versions that leave it unidentified.
///
/// iOS 26 identifies the control `BackButton`, which is what the host's `back` step selects
/// (`OS_BACK_BUTTON` in `bajutsu/common/drivers/base/_shared.py`). Measured on iOS 18.6, it carries
/// no identifier, and its label is the previous screen's title, so neither field selects it. What
/// does is the accessibility trait bit UIKit sets on it and on no app-provided bar button, including
/// one that draws a chevron and reads "Back". Position is no substitute: a right-to-left layout moves
/// the control to the other edge.
public enum BackButton {
    /// iOS 26's own identifier, adopted as the cross-version one.
    public static let identifier = "BackButton"
    /// `UIAccessibilityTraitBackButton`. UIKit does not publish it, so a future iOS dropping it
    /// leaves the control unidentified and `back` failing with no match, never tapping another one.
    static let traitBit: UInt64 = 1 << 27

    /// Whether a snapshot node's raw accessibility trait mask marks it as the back button.
    public static func isMarked(rawTraits: UInt64) -> Bool {
        rawTraits & traitBit != 0
    }
}

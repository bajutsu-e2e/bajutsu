import Foundation

/// An alert title's backing.
///
/// Inert: a title is read for matching, never acted on, so a tap by its
/// handle fails the `SystemAlertButtonBacking` cast in `tapSystemAlertButton` and reports not found.
///
/// An `NSObject` so the type reads as an identity token rather than a namespace.
internal final class SystemAlertTitleBacking: NSObject {
    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}

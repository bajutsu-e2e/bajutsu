import Foundation

/// The notification banner's backing (BE-0416).
///
/// Inert: nothing ever acts on a banner by handle —
/// Unit 3's dismiss is a raw-coordinate swipe through the existing `/swipe` route, not a tap
/// resolved from this snapshot — but `ElementSnapshot.backingElement` still needs some identity.
///
/// An `NSObject` so the type reads as an identity token rather than a namespace.
internal final class NotificationBannerBacking: NSObject {
    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}

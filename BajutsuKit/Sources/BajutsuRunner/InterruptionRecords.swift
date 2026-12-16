import Foundation

/// Everything recorded since the last drain, oldest first within each list.
public struct InterruptionRecords: Sendable, Equatable {
    /// The label of each answer, monitor and resolving read alike.
    public var tapped: [String] = []
    /// Per entry of `tapped`, what the rule matched that alert by.
    public var tappedAlerts: [[String]] = []
    /// Per entry of `tapped`, the surface of the rule that answered it.
    public var tappedSurfaces: [AlertSurface] = []
    /// The buttons of each declined alert.
    public var declined: [[String]] = []
    /// The text of each cleared notification banner.
    public var banners: [String] = []
    /// Per entry of `tapped`, the synthesis id of every press behind it (BE-0462).
    ///
    /// That is the first press,
    /// and any re-press of the same showing made before this drain. Empty for an answer recorded
    /// with no marked touch.
    public var tappedSynthesisIds: [[String]] = []
    /// Per entry of `banners`, the synthesis id of the swipe the runner synthesized for it, if any.
    ///
    /// Empty when it did not — the banner was already gone, or never settled. Not
    /// a claim that the swipe cleared it: a banner can outlast a swipe and go on its own.
    public var bannerSynthesisIds: [[String]] = []
    /// The buttons of a SpringBoard alert a resolving read found and no rule identified.
    public var unidentified: [[String]] = []
    /// The showings the runner stopped pressing.
    public var gaveUp: [GaveUpRecord] = []
}

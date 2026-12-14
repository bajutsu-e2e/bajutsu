import Foundation

/// One observed screen-transition event, surfaced to the host app.
///
/// This is the same data `BajutsuScreen` reports to the collector, exposed in-app so the UI can show what
/// BajutsuKit actually observed (mirrors `BajutsuExchange` / `BajutsuExchangeStore`).
public struct BajutsuScreenTransition: Identifiable {
    /// Identity for SwiftUI lists.
    public let id: UUID = .init()
    /// The kind of transition.
    public let kind: String
    /// The position of this transition among those observed.
    public let seq: Int
}

import Foundation

/// One captured exchange, surfaced to the host app.
///
/// This is the same data BajutsuNet POSTs to the collector, exposed in-app so the UI can show what BajutsuKit actually
/// observed (distinct from the app's own response handling).
public struct BajutsuExchange: Identifiable {
    /// Identity for SwiftUI lists.
    public let id: UUID = .init()
    /// The HTTP method.
    public let method: String
    /// The full request URL.
    public let url: String
    /// The URL path.
    public let path: String
    /// The response status, nil when no response arrived.
    public let status: Int?
    /// How long the exchange took, in milliseconds.
    public let durationMs: Double
    /// The transport error, nil on success.
    public let error: String?
}

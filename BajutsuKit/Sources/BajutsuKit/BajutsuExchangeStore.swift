import Foundation

/// Observable store of the exchanges BajutsuKit captured, for the host app to display.
///
/// `BajutsuNet` records into the shared instance after each request completes; mutations are marshaled to
/// the main thread so SwiftUI can bind to it directly.
public final class BajutsuExchangeStore: ObservableObject {
    /// The store BajutsuKit records into.
    public static let shared = BajutsuExchangeStore()

    /// Every captured exchange, in completion order.
    @Published public private(set) var exchanges: [BajutsuExchange] = []

    /// The most recent exchange (nil until the first request completes).
    public var latest: BajutsuExchange? { self.exchanges.last }

    private init() {
        // Private so that `shared` stays the only store.
    }

    internal func record(_ exchange: BajutsuExchange) {
        if Thread.isMainThread {
            self.exchanges.append(exchange)
        } else {
            DispatchQueue.main.async { self.exchanges.append(exchange) }
        }
    }

    deinit {
        // `shared` lives as long as the process, so there is nothing to release.
    }
}

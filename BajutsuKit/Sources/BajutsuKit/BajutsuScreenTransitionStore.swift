import Foundation

/// Observable store of the screen transitions BajutsuKit observed, for the host app to display.
///
/// `BajutsuScreen` records into the shared instance after each observed transition; mutations are marshaled
/// to the main thread so SwiftUI can bind to it directly.
public final class BajutsuScreenTransitionStore: ObservableObject {
    /// The store BajutsuKit records into.
    public static let shared = BajutsuScreenTransitionStore()

    /// Every observed transition, in occurrence order.
    @Published public private(set) var transitions: [BajutsuScreenTransition] = []

    /// The most recent transition (nil until the first is observed).
    public var latest: BajutsuScreenTransition? { self.transitions.last }

    private init() {
        // Private so that `shared` stays the only store.
    }

    internal func record(_ transition: BajutsuScreenTransition) {
        if Thread.isMainThread {
            self.transitions.append(transition)
        } else {
            DispatchQueue.main.async { self.transitions.append(transition) }
        }
    }

    deinit {
        // `shared` lives as long as the process, so there is nothing to release.
    }
}

/// The provider calls the executor makes, each already wrapped by the caller in whatever main-thread
/// hop and exception catch its context needs. `APIHandler` supplies the serialized hop; a unit test
/// can call a fake provider directly.
internal struct StepActuators {
    /// The read a wait or an assertion polls.
    internal var snapshot: () -> [ElementSnapshot]
    /// The read a tap resolves against: the tree `GET /elements` returns, whatever the tuning.
    internal var tapSnapshot: () -> [ElementSnapshot]
    /// Taps one element of a `tapSnapshot` read as `POST /tap` with its handle does.
    internal var tap: (_ element: ElementSnapshot, _ taps: Int, _ duration: Double) -> TapDelivered
    internal var typeText: (String) -> TapResult

    /// Calls *provider* on the current thread, with no hop and no catch.
    internal static func direct(_ provider: ElementProviding) -> Self {
        Self.direct(provider, tuning: ExecutorTuning())
    }

    /// `direct`, with *tuning* picking the read.
    internal static func direct(_ provider: ElementProviding, tuning: ExecutorTuning) -> Self {
        Self(
            snapshot: tuning.leanRead ? { provider.queryResolvableElements() } : { provider.queryElements() },
            tapSnapshot: { provider.queryElements() },
            tap: { TapDelivered(result: provider.tap(backingElement: $0.backingElement, taps: $1, duration: $2)) },
            typeText: { provider.typeText($0) }
        )
    }
}

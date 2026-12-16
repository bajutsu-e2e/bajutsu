/// The `/scenario` executor's own share of a step, set by the tap synthesis mode (BE-0409).
///
/// The non-public routes already trade XCUITest's guarantees for speed, so the executor's
/// timing-sensitive shortcuts ride with them rather than behind switches of their own; `public`
/// keeps today's executor exactly.
internal struct ExecutorTuning: Equatable {
    // Measured on an iPhone 17 Pro Simulator (BE-0409): the landmark of a tab switch shows within
    // a few reads of the tap, so polling at 5 ms for the first second finds it a cadence sooner.
    private static let fastInterval: Double = 0.005
    private static let fastWindowMs: Double = 1_000

    /// Reads through `ElementProviding.queryResolvableElements()`, which may ask for fewer attributes
    /// than `queryElements()`.
    internal var leanRead: Bool = false
    /// The cadence of a wait's reads for `fastPollWindowMs` after an actuation; nil keeps
    /// `pollInterval` throughout.
    internal var fastPollInterval: Double?
    internal var fastPollWindowMs: Double = 0.0

    internal init() {
        // The `public` executor: every shortcut off.
    }

    internal init(mode: TapSynthesisMode) {
        guard mode != .public else {
            return
        }
        self.leanRead = true
        self.fastPollInterval = Self.fastInterval
        self.fastPollWindowMs = Self.fastWindowMs
    }
}

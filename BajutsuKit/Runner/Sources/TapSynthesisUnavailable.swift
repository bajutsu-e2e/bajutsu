import BajutsuRunner

/// Why the runner cannot deliver taps the way `BAJUTSU_TAP_SYNTHESIS` asked.
///
/// The runner refuses to serve on it (`RunnerUITest`) rather than fall back to another mode.
internal struct TapSynthesisUnavailable: Error, CustomStringConvertible {
    internal let mode: TapSynthesisMode
    internal let reason: String
    internal var description: String { "tapSynthesis \(self.mode.rawValue) is unavailable: \(self.reason)" }
}

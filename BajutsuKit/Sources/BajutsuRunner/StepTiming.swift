/// Where one step's time went, in milliseconds.
internal struct StepTiming: Equatable {
    internal var totalMs: Double = 0.0
    internal var snapshotMs: Double = 0.0
    internal var resolveMs: Double = 0.0
    internal var actuateMs: Double = 0.0
    internal var sleepMs: Double = 0.0
    internal var polls: Int = 0
}

/// What one `/scenario` bundle did, gathered inside its hold of the operations queue.
internal struct BundledRun {
    internal let outcomes: [StepOutcome]
    /// How long the bundle waited for the queue.
    internal let queueMs: Double
    internal let drained: InterruptionRecords
}

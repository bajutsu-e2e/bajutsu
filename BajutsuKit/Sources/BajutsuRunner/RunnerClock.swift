import Foundation

/// The monotonic clock the host marks an actuation on and captures are stamped with.
public enum RunnerClock {
    private static let millisecondsPerSecond: Double = 1_000

    /// Milliseconds of system uptime.
    public static func nowMs() -> Int64 {
        Int64(ProcessInfo.processInfo.systemUptime * millisecondsPerSecond)
    }
}

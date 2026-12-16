/// How many times the interruption monitor has run.
///
/// A fast tap reads it to tell that XCUITest's interruption check answered an alert rather than
/// found none: both report success (BE-0409). Touched on the main thread only, where XCUITest calls
/// the monitor.
internal enum InterruptionMonitorActivity {
    nonisolated(unsafe) internal static var runs: Int = 0
}

import Foundation

/// Abstraction over XCUITest element access.
///
/// The library never imports XCTest;
/// the real implementation is provided by the consuming UI test target.
public protocol ElementProviding: AnyObject {
    /// Return a snapshot of all on-screen elements. Called on the main thread.
    func queryElements() -> [ElementSnapshot]

    /// The device screen size in points, for the `scroll` action's on-screen stop condition
    /// (BE-0326). The flattened element tree excludes the app window, so the true viewport cannot be
    /// inferred from it. Called on the main thread.
    func screenSize() -> (width: Double, height: Double)

    /// Tap the element identified by its backing reference.
    func tap(backingElement: AnyObject, taps: Int, duration: TimeInterval) -> TapResult

    /// Whether the element identified by its backing reference is reachable at its own point right
    /// now, without acting on it. `.ok` means hittable, `.notHittable` means resolved but covered
    /// (or otherwise unreachable); `.stale` / `.notFound` mirror `tap`'s own resolution outcomes, so
    /// a caller distinguishes "covered" from "the handle no longer resolves" the same way it already
    /// does for a tap attempt.
    func isHittable(backingElement: AnyObject) -> TapResult

    /// Tap a raw screen coordinate.
    func tapPoint(x pointX: Double, y pointY: Double) -> TapResult

    /// Tap a raw screen coordinate *taps* times, each touch held *duration* seconds.
    func tapPoint(x pointX: Double, y pointY: Double, taps: Int, duration: TimeInterval) -> TapResult

    /// Perform a two-finger gesture (pinch or rotate) on the element.
    func gesture(backingElement: AnyObject, kind: String, scale: Double, radians: Double) -> TapResult

    /// Swipe between two screen coordinates.
    func swipe(fromX: Double, fromY: Double, toX: Double, toY: Double) -> TapResult

    /// Scroll (a non-inertial drag) between two screen coordinates (BE-0326). Unlike `swipe`, the
    /// drag travels at a speed its length can stop from (`ScrollVelocity`), so the scroll view stops
    /// where the gesture left it rather than flinging past the target with momentum — the contract
    /// the `scroll` action's bounded re-query loop relies on.
    func scroll(fromX: Double, fromY: Double, toX: Double, toY: Double) -> TapResult

    /// Type text into the focused element.
    func typeText(_ text: String) -> TapResult

    /// Delete `count` characters from the end of the focused field (backspace; BE-0265).
    func deleteText(count: Int) -> TapResult

    /// Press the key named `key`, one of `PressKeys.names`, `count` times on whatever holds focus
    /// (BE-0527). The transports reject any other name before this is called.
    func pressKey(_ key: String, count: Int) -> TapResult

    /// Move the picker wheel identified by its backing reference to the row whose value is `value`
    /// (BE-0356), reporting `.valueNotFound` when the wheel never shows it.
    ///
    /// The detection cannot be left to the platform: `adjust(toPickerWheelValue:)` neither throws
    /// nor returns anything, and records a missed value as a soft `XCTIssue` that the resident
    /// runner's `continueAfterFailure` deliberately tolerates. An implementation must therefore read
    /// the wheel's resulting value back and compare it itself.
    func setPickerValue(backingElement: AnyObject, value: String) -> TapResult

    /// Snapshot the buttons of a presented iOS SpringBoard system alert (a permission prompt),
    /// empty when none is up (BE-0316). The alert is out of the app's process, so this queries a
    /// second, on-demand SpringBoard handle rather than the app under test.
    func querySystemAlertButtons() -> [ElementSnapshot]

    /// Tap the SpringBoard alert button identified by its backing reference (BE-0316).
    func tapSystemAlertButton(backingElement: AnyObject) -> TapResult

    /// Snapshot a foreground notification banner's own frame, empty when none is up (BE-0416).
    /// Distinct from `querySystemAlertButtons`: a different SpringBoard element
    /// (`NotificationShortLookView`), matched against SpringBoard's whole tree rather than
    /// `alerts`. At most one ever matches — iOS coalesces concurrent banners. The proactive guard
    /// polls this between interactions; the interruption monitor that clears a banner blocking an
    /// in-flight interaction never calls it, since it already holds the element XCUITest handed it.
    func queryNotificationBanner() -> [ElementSnapshot]

    /// Capture a screenshot as PNG data.
    func screenshot() -> Data?

    /// Capture the screen as a luminance grid with cells `cellPoints` points on a side (BE-0547),
    /// nil when the capture or the pixel read fails.
    func renderGrid(cellPoints: Int) -> RenderGridCapture?

    /// Activate the app named by `bundleId` — installed or not yet running, and never launched by
    /// the test target — and make it the target every other method in this protocol addresses,
    /// until a matching `leaveApp()`. Nests: a second `enterApp` before a `leaveApp`
    /// pushes onto the app the first `enterApp` already pushed, and `leaveApp` pops back to it, not
    /// past it.
    func enterApp(bundleId: String) -> AppActivationResult

    /// Leave the most recently entered app and re-activate the one beneath it — the test target
    /// itself, if this is the outermost `leaveApp()`. A `leaveApp()` with no matching
    /// `enterApp()` is a caller error the implementation tolerates rather than traps: it leaves the
    /// stack at its seed and reports `.ok`.
    func leaveApp() -> AppActivationResult

    /// Make the app named by `bundleId` the base every other method addresses, replacing the test
    /// target at the bottom of the stack, without activating it (BE-0447). Whichever app is in front
    /// stays in front; an `enterApp` block above the base is left where it is.
    func targetApp(bundleId: String)

    /// Hand `url` to the operating system for the app at the top of the stack — the innermost
    /// `enterApp`'s, else the base — and wait, on the same bounded poll as `enterApp`, until that app
    /// holds the foreground (BE-0487). The app on the stack is unchanged either way.
    func openUrl(_ url: String) -> AppOpenResult

    /// Simulate the device's location at (`lat`, `lon`) through `XCUIDevice.shared.location`
    /// (BE-0475). On a Simulator the value is device-wide and outlives the runner's process, like
    /// `simctl location set`, so the host clears it at every lease start (`simctl location clear` on a
    /// Simulator, `clearLocation` on a real device).
    func setLocation(lat: Double, lon: Double) -> LocationResult

    /// Stop simulating the device's location by assigning `nil` (BE-0475).
    func clearLocation() -> LocationResult

    /// Rotate the device through `XCUIDevice.shared.orientation` (BE-0585). The app follows later,
    /// so the host waits on `readOrientation`.
    func setOrientation(_ orientation: DeviceOrientationName) -> OrientationResult

    /// Read the device orientation and the app window's size, without rotating (BE-0585).
    func readOrientation() -> OrientationResult

    /// Pose the hinge at `angle` degrees through `XCUIDevice.shared.hinge` and report the angle read
    /// back (BE-0582). The setter jumps instantly; the host waits on the read-back, not a pause.
    func setPosture(angle: Double) -> PostureResult

    /// Read the hinge angle in degrees, without posing it (BE-0582).
    func readPosture() -> PostureResult

    /// Pose the hinge by sending the HID event Device Hub sends, for the runtimes whose
    /// `XCUIDevice.hinge` setter is unsupported (BE-0582 unit 4). The angle in the reply is read
    /// back through CoreMotion's angle manager once the sweep has been sent.
    func setPostureHID(angle: Double) -> PostureResult

    /// Read the hinge angle through CoreMotion's angle manager, without posing it (BE-0582 unit 4).
    func readPostureHID() -> PostureResult

    /// The target app's own process state, so the driver can tell a crash from a missing element.
    ///
    /// `XCUIApplication.state` answers this directly, which the element tree cannot: an empty or
    /// unexpected tree is equally consistent with a system alert covering the app or a deliberate
    /// `background` step, while a backgrounded-but-alive app reports a running state here and never
    /// `notRunning` (BE-0424).
    func appState() -> AppRunState

    /// The element tree the `/scenario` executor resolves against when its tap synthesis is not
    /// `public` (BE-0409): it may carry only what a selector reads and leave out what another
    /// process draws, so `/elements` never answers with it.
    func queryResolvableElements() -> [ElementSnapshot]
}

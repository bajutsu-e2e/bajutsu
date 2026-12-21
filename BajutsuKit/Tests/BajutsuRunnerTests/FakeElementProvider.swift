import Foundation

@testable import BajutsuRunner

internal final class FakeElementProvider: ElementProviding {
    private static let pngLeadByte: UInt8 = 0x89
    private static let width: Double = 390
    private static let height: Double = 844

    internal var elementsToReturn: [ElementSnapshot] = []
    internal var tapResult: TapResult = .ok
    internal var screenshotData: Data? = Data([FakeElementProvider.pngLeadByte] + Array("PNG".utf8))
    // When set, `tap` raises this NSException instead of returning — standing in for the XCUITest
    // "No matches found" interaction failure the runner must survive (the Router catches it as stale).
    internal var tapRaises: NSException?
    // When set, `queryElements` raises this — standing in for an `app.snapshot()` that raises while
    // the UI is in flux (the Router catches it as an empty screen, not a runner crash).
    internal var queryRaises: NSException?
    // When set, the SpringBoard query raises this, as an alert torn down mid-read can.
    internal var systemAlertQueryRaises: NSException?
    /// Runs at the top of `queryElements`, on the main thread the operation has already taken.
    ///
    /// A test holds it there to check what the runner still answers meanwhile (BE-0287).
    internal var beforeQueryElements: (() -> Void)?

    internal var isHittableResult: TapResult = .ok

    /// When set, every touch actuation that lands marks itself here, as the real provider does (BE-0462).
    ///
    /// Nil by default, so the parity tests' replies carry no `synthesisId` the legacy `Router`
    /// could never produce.
    internal var ledger: SynthesisLedger?
    /// How many times `gesture` synthesizes per call, standing in for the opt-in retry's attempts.
    internal var gestureAttempts: Int = 1

    internal var tapCalls: [TapCall] = []
    internal var isHittableCalls: [AnyObject] = []
    internal var tapPointCalls: [(x: Double, y: Double)] = []
    internal var gestureCalls: [GestureCall] = []
    internal var swipeCalls: [DragCall] = []
    internal var scrollCalls: [DragCall] = []
    internal var typeCalls: [String] = []
    internal var deleteTextCalls: [Int] = []
    internal var pressKeyCalls: [(key: String, count: Int)] = []
    // The picker-wheel rows `setPickerValue` records, and the result it reports (BE-0356). Kept apart
    // from the shared `tapResult` so a test can script a `.valueNotFound` wheel without changing what
    // every other actuation returns.
    internal var setPickerValueResult: TapResult = .ok
    internal var setPickerValueCalls: [(backingElement: AnyObject, value: String)] = []
    // The SpringBoard alert buttons `/systemAlert/query` returns, and the taps it records (BE-0316).
    internal var systemAlertButtons: [ElementSnapshot] = []
    internal var systemAlertTapCalls: [AnyObject] = []
    // How many times `/systemAlert/query` or a resolving read checked SpringBoard and read the app
    // tree, and hooks that change the screen after a press — what the BE-0461 resolution tests
    // observe and drive.
    internal var systemAlertQueryCalls: Int = 0
    internal var queryElementsCalls: Int = 0
    internal var afterSystemAlertTap: (() -> Void)?
    internal var afterTap: (() -> Void)?
    // What `/app/state` reports (BE-0424). A live app by default, so every existing test keeps the
    // behavior it had before this route existed.
    internal var appRunState: AppRunState = .runningForeground
    // The notification banner `/notificationBanner/query` returns, empty when none is up (BE-0416).
    internal var notificationBanner: [ElementSnapshot] = []
    // What `enterApp`/`leaveApp` report, and the bundle ids `enterApp` was called with.
    // Kept apart from `tapResult` since these calls never resolve an element.
    internal var enterAppResult: AppActivationResult = .ok
    internal var leaveAppResult: AppActivationResult = .ok
    internal var enterAppCalls: [String] = []
    internal var leaveAppCalls: Int = 0
    // The bundle ids `targetApp` was called with (BE-0447).
    internal var targetAppCalls: [String] = []
    // What `openUrl` reports, and the URLs it was called with (BE-0487).
    internal var openUrlResult: AppOpenResult = .ok
    internal var openUrlCalls: [String] = []
    // What the location routes report, and the coordinates `setLocation` was called with; a
    // `clearLocation` call records nil (BE-0475).
    internal var locationResult: LocationResult = .ok
    internal var locationCalls: [RecordedCoordinate?] = []
    // What the orientation routes report, and what `setOrientation` was called with (BE-0585).
    internal var orientationResult: OrientationResult = .ok(
        orientation: "portrait",
        width: FakeElementProvider.width,
        height: FakeElementProvider.height,
        foldable: false
    )
    internal var orientationCalls: [DeviceOrientationName] = []
    // What the posture routes report, and the angles `setPosture` was called with (BE-0582).
    internal var postureResult: PostureResult = .ok(angle: 0)
    internal var postureCalls: [Double] = []
    internal var postureHIDCalls: [Double] = []

    internal var screenSizeValue: (width: Double, height: Double) = (
        FakeElementProvider.width, FakeElementProvider.height
    )
    /// What `renderGrid` returns, and the cell sizes it was asked for.
    internal var renderGridResult: RenderGridCapture?
    internal private(set) var renderGridCalls: [Int] = []
    /// What the executor's lean read returns under a non-public tap synthesis (BE-0409); nil falls
    /// back to `queryElements`, as the protocol's default does.
    internal var resolvableElementsToReturn: [ElementSnapshot]?
    // swiftlint:disable:previous discouraged_optional_collection
    internal var queryResolvableElementsCalls: Int = 0
    internal var tapPointVariants: [(taps: Int, duration: TimeInterval)] = []

    internal func queryElements() -> [ElementSnapshot] {
        self.beforeQueryElements?()
        self.queryElementsCalls += 1
        if let exception = self.queryRaises { exception.raise() }
        return self.elementsToReturn
    }

    internal func queryResolvableElements() -> [ElementSnapshot] {
        guard let lean = self.resolvableElementsToReturn else {
            return self.queryElements()
        }
        self.queryResolvableElementsCalls += 1
        return lean
    }

    internal func tap(backingElement: AnyObject, taps: Int, duration: TimeInterval) -> TapResult {
        self.tapCalls.append(TapCall(backingElement: backingElement, taps: taps, duration: duration))
        if let exception = self.tapRaises {
            // Raised inside the marked touch when a ledger is set, as XCUITest raises mid-interaction.
            if let ledger {
                ledger.mark { exception.raise() }
            } else {
                exception.raise()
            }
        }
        self.touched(self.tapResult)
        self.afterTap?()
        return self.tapResult
    }

    internal func isHittable(backingElement: AnyObject) -> TapResult {
        self.isHittableCalls.append(backingElement)
        return self.isHittableResult
    }

    internal func tapPoint(x pointX: Double, y pointY: Double) -> TapResult {
        self.tapPoint(x: pointX, y: pointY, taps: 1, duration: 0)
    }

    internal func tapPoint(x pointX: Double, y pointY: Double, taps: Int, duration: TimeInterval) -> TapResult {
        self.tapPointCalls.append((pointX, pointY))
        self.tapPointVariants.append((taps, duration))
        self.touched(self.tapResult)
        return self.tapResult
    }

    internal func gesture(backingElement: AnyObject, kind: String, scale: Double, radians: Double) -> TapResult {
        self.gestureCalls.append(
            GestureCall(backingElement: backingElement, kind: kind, scale: scale, radians: radians)
        )
        for _ in 0..<self.gestureAttempts { self.touched(self.tapResult) }
        return self.tapResult
    }

    internal func swipe(fromX: Double, fromY: Double, toX: Double, toY: Double) -> TapResult {
        self.swipeCalls.append(DragCall(fromX: fromX, fromY: fromY, toX: toX, toY: toY))
        self.touched(self.tapResult)
        return self.tapResult
    }

    internal func scroll(fromX: Double, fromY: Double, toX: Double, toY: Double) -> TapResult {
        self.scrollCalls.append(DragCall(fromX: fromX, fromY: fromY, toX: toX, toY: toY))
        self.touched(self.tapResult)
        return self.tapResult
    }

    internal func screenSize() -> (width: Double, height: Double) { self.screenSizeValue }

    internal func typeText(_ text: String) -> TapResult {
        self.typeCalls.append(text)
        return self.tapResult
    }

    internal func deleteText(count: Int) -> TapResult {
        self.deleteTextCalls.append(count)
        return self.tapResult
    }

    internal func pressKey(_ key: String, count: Int) -> TapResult {
        self.pressKeyCalls.append((key, count))
        return self.tapResult
    }

    internal func setPickerValue(backingElement: AnyObject, value: String) -> TapResult {
        self.setPickerValueCalls.append((backingElement, value))
        self.touched(self.setPickerValueResult)
        return self.setPickerValueResult
    }

    internal func querySystemAlertButtons() -> [ElementSnapshot] {
        self.systemAlertQueryCalls += 1
        if let exception = self.systemAlertQueryRaises { exception.raise() }
        return self.systemAlertButtons
    }

    internal func tapSystemAlertButton(backingElement: AnyObject) -> TapResult {
        self.systemAlertTapCalls.append(backingElement)
        self.touched(self.tapResult)
        self.afterSystemAlertTap?()
        return self.tapResult
    }

    internal func queryNotificationBanner() -> [ElementSnapshot] {
        self.notificationBanner
    }

    internal func screenshot() -> Data? {
        PhaseLog.shared.measure("grab") { self.screenshotData }
    }

    internal func renderGrid(cellPoints: Int) -> RenderGridCapture? {
        self.renderGridCalls.append(cellPoints)
        return self.renderGridResult
    }

    internal func enterApp(bundleId: String) -> AppActivationResult {
        self.enterAppCalls.append(bundleId)
        return self.enterAppResult
    }

    internal func leaveApp() -> AppActivationResult {
        self.leaveAppCalls += 1
        return self.leaveAppResult
    }

    internal func targetApp(bundleId: String) {
        self.targetAppCalls.append(bundleId)
    }

    internal func openUrl(_ url: String) -> AppOpenResult {
        self.openUrlCalls.append(url)
        return self.openUrlResult
    }

    internal func setLocation(lat: Double, lon: Double) -> LocationResult {
        self.locationCalls.append([lat, lon])
        return self.locationResult
    }

    internal func setOrientation(_ orientation: DeviceOrientationName) -> OrientationResult {
        self.orientationCalls.append(orientation)
        return self.orientationResult
    }

    internal func readOrientation() -> OrientationResult {
        self.orientationResult
    }

    internal func setPosture(angle: Double) -> PostureResult {
        self.postureCalls.append(angle)
        if case .ok = self.postureResult {
            return .ok(angle: angle)
        }
        return self.postureResult
    }

    internal func readPosture() -> PostureResult {
        self.postureResult
    }

    internal func setPostureHID(angle: Double) -> PostureResult {
        self.postureHIDCalls.append(angle)
        if case .ok = self.postureResult {
            return .ok(angle: angle)
        }
        return self.postureResult
    }

    internal func readPostureHID() -> PostureResult {
        self.postureResult
    }

    internal func clearLocation() -> LocationResult {
        self.locationCalls.append(nil)
        return self.locationResult
    }

    internal func appState() -> AppRunState { self.appRunState }

    /// Marks one synthesis unless *result* is one the real provider returns before touching anything.
    private func touched(_ result: TapResult) {
        switch result {
        case .ok, .valueNotFound:
            self.ledger?.mark(noTouch)

        case .stale, .notFound, .notHittable:
            break
        }
    }

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}

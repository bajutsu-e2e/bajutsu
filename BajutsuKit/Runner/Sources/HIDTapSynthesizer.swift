import BajutsuRunner
import XCTest

/// Digitizer events from the runner into the Simulator's HID event system.
///
/// The touch takes the system's own touch path from the event system on, as a finger's does:
/// whatever is frontmost at the point receives it, a system alert or the keyboard included. Its
/// ledger window spans the dispatch, so a drop the event system logs inside it is judged against
/// it (BE-0462).
internal final class HIDTapSynthesizer: TapSynthesizing {
    internal let mode: TapSynthesisMode = .hid
    private let touch: SimulatorHIDTouch
    private let app: () -> XCUIApplication
    private let screenSize: () -> (width: Double, height: Double)

    /// *screenSize* is the app window's size in points, which the provider already caches.
    internal init(
        touch: SimulatorHIDTouch,
        app: @escaping () -> XCUIApplication,
        screenSize: @escaping () -> (width: Double, height: Double)
    ) {
        self.touch = touch
        self.app = app
        self.screenSize = screenSize
    }

    internal func tap(x pointX: Double, y pointY: Double, taps: Int, duration: Double) -> TapDelivery {
        let orientation: Int = BJPrivateXCTest.interfaceOrientation(of: self.app())
        let size: (width: Double, height: Double) = self.screenSize()
        return SynthesisLedger.shared.markDelivery {
            for index in 0..<max(taps, 1) {
                if index > 0 { Thread.sleep(forTimeInterval: TapTiming.multiTapGap) }
                guard
                    self.touch.press(x: pointX, y: pointY, size: size, orientation: orientation, hold: duration)
                else {
                    return .failed("the HID event system did not build the touch at (\(pointX), \(pointY))")
                }
            }
            return .delivered
        }
    }

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}

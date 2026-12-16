import BajutsuRunner
import XCTest

/// `XCUICoordinate.tap()`: today's behavior, XCUITest's waits included.
internal final class PublicTapSynthesizer: TapSynthesizing {
    private static let doubleTapCount: Int = 2

    internal let mode: TapSynthesisMode = .public
    private let app: () -> XCUIApplication

    internal init(app: @escaping () -> XCUIApplication) {
        self.app = app
    }

    internal func tap(x pointX: Double, y pointY: Double, taps: Int, duration: Double) -> TapDelivery {
        let origin: XCUICoordinate = self.app().coordinate(withNormalizedOffset: .zero)
        let point: XCUICoordinate = origin.withOffset(CGVector(dx: pointX, dy: pointY))
        SynthesisLedger.shared.mark {
            if duration > 0 {
                point.press(forDuration: duration)
            } else if taps >= Self.doubleTapCount {
                point.doubleTap()
            } else {
                point.tap()
            }
        }
        return .delivered
    }

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}

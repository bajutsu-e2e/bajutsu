import BajutsuRunner
import XCTest

extension XcuitestElementProvider {
    private static let bytesPerPixel: Int = 4
    private static let bitsPerComponent: Int = 8

    // `pngRepresentation` drops the image's orientation, so a foldable's inner display, whose bitmap
    // is rotated, would be saved on its side (BE-0582). An upright capture is passed through as is.
    private static func uprightPNG(_ screenshot: XCUIScreenshot) -> Data {
        let image: UIImage = screenshot.image
        guard image.imageOrientation != .up else {
            return screenshot.pngRepresentation
        }
        let format: UIGraphicsImageRendererFormat = .init()
        format.scale = image.scale
        format.opaque = true
        return UIGraphicsImageRenderer(size: image.size, format: format).pngData { _ in
            image.draw(at: .zero)
        }
    }

    internal func screenshot() -> Data? {
        // A device-group member that is not in front still gets the screen as it is (BE-0447): the
        // evidence for its `AppNotInFront` failure is whatever app was in front instead.
        // A landscape app is captured from the screen too: `app.screenshot()` crops it against the
        // portrait bitmap, keeping a corner of the UI on a black canvas (BE-0585). The window's
        // shape decides, since a half turn can leave the app in landscape. A foldable's open display
        // held in portrait is wide too, and the screen capture saves it upright as well.
        // An app that rotates itself moves the window with no `/orientation` call, and a capture can
        // land mid-turn, so this read is neither served from the cache nor left in it. Read once, so
        // the width and height cannot come from either side of a turn.
        let log: PhaseLog = .shared
        self.frameCache.invalidate()
        let inFront: Bool = log.measure("app_state") { self.app.state == .runningForeground }
        let frame: CGRect = inFront ? log.measure("frame") { self.appFrame } : .zero
        self.frameCache.invalidate()
        let fromApp: Bool = frame != .zero && frame.width <= frame.height
        let shot: XCUIScreenshot = log.measure("grab") {
            fromApp ? self.app.screenshot() : XCUIScreen.main.screenshot()
        }
        return log.measure("encode") { Self.uprightPNG(shot) }
    }

    internal func renderGrid(cellPoints: Int) -> RenderGridCapture? {
        let capturedAt: Int64 = RunnerClock.nowMs()
        // The whole screen, whichever app is in front: the wait judges what a user sees.
        let image: UIImage = XCUIScreen.main.screenshot().image
        // Redrawing bakes the image's orientation in and fixes the pixel layout, which the capture's
        // own `cgImage` guarantees neither of.
        let width: Int = .init((image.size.width * image.scale).rounded())
        let height: Int = .init((image.size.height * image.scale).rounded())
        let bytesPerRow: Int = width * Self.bytesPerPixel
        var pixels = [UInt8](repeating: 0, count: bytesPerRow * height)
        let drawn: Bool = pixels.withUnsafeMutableBytes { buffer -> Bool in
            guard
                let context = CGContext(
                    data: buffer.baseAddress,
                    width: width,
                    height: height,
                    bitsPerComponent: Self.bitsPerComponent,
                    bytesPerRow: bytesPerRow,
                    space: CGColorSpaceCreateDeviceRGB(),
                    bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue
                )
            else { return false }
            // UIKit draws top-down; a bitmap context counts from the bottom.
            context.translateBy(x: 0, y: CGFloat(height))
            context.scaleBy(x: 1, y: -1)
            UIGraphicsPushContext(context)
            image.draw(in: CGRect(x: 0, y: 0, width: width, height: height))
            UIGraphicsPopContext()
            return true
        }
        guard drawn else {
            return nil
        }
        let cell: Int = max(1, Int((CGFloat(cellPoints) * image.scale).rounded()))
        guard
            let grid = LumaGrid.compute(
                pixels: pixels,
                width: width,
                height: height,
                bytesPerRow: bytesPerRow,
                cell: cell
            )
        else { return nil }
        return RenderGridCapture(
            columns: grid.columns,
            rows: grid.rows,
            luma: grid.luma,
            capturedAt: capturedAt
        )
    }
}

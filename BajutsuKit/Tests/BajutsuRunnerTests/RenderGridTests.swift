import XCTest
@testable import BajutsuRunner

/// `/render-grid` and `/clock` (BE-0547), and the arithmetic the device runs over its pixels.
final class RenderGridTests: XCTestCase {
    private enum UnexpectedShape: Error { case output }

    /// An RGBA image whose pixel at (x, y) is the grey `value(x, y)`.
    private func image(width: Int, height: Int, value: (Int, Int) -> UInt8) -> [UInt8] {
        var pixels = [UInt8]()
        for y in 0..<height {
            for x in 0..<width {
                let grey = value(x, y)
                pixels += [grey, grey, grey, 255]
            }
        }
        return pixels
    }

    func testEachCellIsTheMeanOfItsOwnPixels() {
        let pixels = image(width: 4, height: 2) { x, _ in x < 2 ? 10 : 200 }
        let grid = LumaGrid.compute(pixels: pixels, width: 4, height: 2, bytesPerRow: 16, cell: 2)
        XCTAssertEqual(grid.columns, 2)
        XCTAssertEqual(grid.rows, 1)
        XCTAssertEqual([UInt8](grid.luma), [10, 200])
    }

    func testACellAtTheEdgeAveragesOnlyThePixelsThatExist() {
        // 3 x 3 with a 2-pixel cell: the right column and the bottom row are one pixel wide.
        let pixels = image(width: 3, height: 3) { x, y in x == 2 && y == 2 ? 90 : 30 }
        let grid = LumaGrid.compute(pixels: pixels, width: 3, height: 3, bytesPerRow: 12, cell: 2)
        XCTAssertEqual(grid.columns, 2)
        XCTAssertEqual(grid.rows, 2)
        XCTAssertEqual([UInt8](grid.luma), [30, 30, 30, 90])
    }

    func testLuminanceWeighsGreenAboveRedAboveBlue() {
        let red = LumaGrid.compute(pixels: [255, 0, 0, 255], width: 1, height: 1, bytesPerRow: 4, cell: 1)
        let green = LumaGrid.compute(pixels: [0, 255, 0, 255], width: 1, height: 1, bytesPerRow: 4, cell: 1)
        let blue = LumaGrid.compute(pixels: [0, 0, 255, 255], width: 1, height: 1, bytesPerRow: 4, cell: 1)
        XCTAssertEqual([red.luma[0], green.luma[0], blue.luma[0]], [76, 149, 28])
    }

    func testTheRouteEncodesTheProvidersGrid() async throws {
        let provider = FakeElementProvider()
        provider.renderGridResult = RenderGridCapture(
            columns: 2, rows: 1, luma: Data([7, 8]), capturedAt: 1234)

        let output = try await APIHandler(provider: provider).renderGrid(.init(query: .init(cell: 4)))

        guard case .ok(let ok) = output, case .json(let body) = ok.body else {
            XCTFail("expected a 200 reply")
            throw UnexpectedShape.output
        }
        XCTAssertEqual(body.columns, 2)
        XCTAssertEqual(body.rows, 1)
        XCTAssertEqual(body.capturedAt, 1234)
        XCTAssertEqual(Data(base64Encoded: body.luma), Data([7, 8]))
        XCTAssertEqual(provider.renderGridCalls, [4])
    }

    func testAFailedCaptureAnswers500() async throws {
        let output = try await APIHandler(provider: FakeElementProvider())
            .renderGrid(.init(query: .init(cell: 4)))
        guard case .internalServerError = output else {
            XCTFail("expected a 500 reply")
            throw UnexpectedShape.output
        }
    }

    func testANonPositiveCellAnswers400WithoutCapturing() async throws {
        let provider = FakeElementProvider()
        let output = try await APIHandler(provider: provider).renderGrid(.init(query: .init(cell: 0)))
        guard case .badRequest = output else {
            XCTFail("expected a 400 reply")
            throw UnexpectedShape.output
        }
        XCTAssertEqual(provider.renderGridCalls, [])
    }

    func testTheClockRouteReadsTheClockCapturesAreStampedWith() async throws {
        let before = RunnerClock.nowMs()
        let output = try await APIHandler(provider: FakeElementProvider()).clock(.init())
        guard case .ok(let ok) = output, case .json(let body) = ok.body else {
            XCTFail("expected a 200 reply")
            throw UnexpectedShape.output
        }
        XCTAssertGreaterThanOrEqual(body.ms, before)
        XCTAssertLessThanOrEqual(body.ms, RunnerClock.nowMs())
    }
}

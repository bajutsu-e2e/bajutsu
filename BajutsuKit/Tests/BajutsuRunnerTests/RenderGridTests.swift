import XCTest

@testable import BajutsuRunner

/// `/render-grid` and `/clock` (BE-0547), and the arithmetic the device runs over its pixels.
internal final class RenderGridTests: XCTestCase {
    private enum UnexpectedShape: Error { case output }

    /// An RGBA image whose pixel at (x, y) is the grey `value(x, y)`.
    private func image(width: Int, height: Int, value: (Int, Int) -> UInt8) -> [UInt8] {
        var pixels: [UInt8] = []
        for row in 0..<height {
            for column in 0..<width {
                let grey: UInt8 = value(column, row)
                pixels += [grey, grey, grey, 255]
            }
        }
        return pixels
    }

    private func compute(pixels: [UInt8], width: Int, height: Int, bytesPerRow: Int, cell: Int) throws -> Grid {
        guard
            let result = LumaGrid.compute(
                pixels: pixels,
                width: width,
                height: height,
                bytesPerRow: bytesPerRow,
                cell: cell
            )
        else {
            XCTFail("expected a luminance grid")
            throw UnexpectedShape.output
        }
        return Grid(columns: result.columns, rows: result.rows, luma: result.luma)
    }

    internal func testEachCellIsTheMeanOfItsOwnPixels() throws {
        let pixels: [UInt8] = self.image(width: 4, height: 2) { column, _ in column < 2 ? 10 : 200 }
        let grid: Grid = try self.compute(pixels: pixels, width: 4, height: 2, bytesPerRow: 16, cell: 2)
        XCTAssertEqual(grid.columns, 2)
        XCTAssertEqual(grid.rows, 1)
        XCTAssertEqual([UInt8](grid.luma), [10, 200])
    }

    internal func testACellAtTheEdgeAveragesOnlyThePixelsThatExist() throws {
        // 3 x 3 with a 2-pixel cell: the right column and the bottom row are one pixel wide.
        let pixels: [UInt8] = self.image(width: 3, height: 3) { column, row in column == 2 && row == 2 ? 90 : 30 }
        let grid: Grid = try self.compute(pixels: pixels, width: 3, height: 3, bytesPerRow: 12, cell: 2)
        XCTAssertEqual(grid.columns, 2)
        XCTAssertEqual(grid.rows, 2)
        XCTAssertEqual([UInt8](grid.luma), [30, 30, 30, 90])
    }

    internal func testLuminanceWeighsGreenAboveRedAboveBlue() throws {
        let values: [Int] = try [[255, 0, 0], [0, 255, 0], [0, 0, 255]].map { rgb in
            let grid: Grid = try self.compute(
                pixels: rgb.map { UInt8($0) } + [255],
                width: 1,
                height: 1,
                bytesPerRow: 4,
                cell: 1
            )
            return Int(grid.luma[0])
        }
        // Within one step of 77/256, 150/256, and 29/256 of full scale, whichever way vImage rounds.
        for (value, expected) in zip(values, [76, 149, 28]) {
            XCTAssertLessThanOrEqual(abs(value - expected), 1, "\(values)")
        }
    }

    internal func testTheRouteEncodesTheProvidersGrid() async throws {
        let provider = FakeElementProvider()
        provider.renderGridResult = RenderGridCapture(
            columns: 2,
            rows: 1,
            luma: Data([7, 8]),
            capturedAt: 1_234
        )

        let output: Operations.renderGrid.Output = try await APIHandler(provider: provider).renderGrid(
            .init(query: .init(cell: 4))
        )

        guard case .ok(let success) = output, case .json(let body) = success.body else {
            XCTFail("expected a 200 reply")
            throw UnexpectedShape.output
        }
        XCTAssertEqual(body.columns, 2)
        XCTAssertEqual(body.rows, 1)
        XCTAssertEqual(body.capturedAt, 1_234)
        XCTAssertEqual(Data(base64Encoded: body.luma), Data([7, 8]))
        XCTAssertEqual(provider.renderGridCalls, [4])
    }

    internal func testAFailedCaptureAnswers500() async throws {
        let output: Operations.renderGrid.Output = try await APIHandler(provider: FakeElementProvider())
            .renderGrid(.init(query: .init(cell: 4)))
        guard case .internalServerError = output else {
            XCTFail("expected a 500 reply")
            throw UnexpectedShape.output
        }
    }

    internal func testANonPositiveCellAnswers400WithoutCapturing() async throws {
        let provider = FakeElementProvider()
        let output: Operations.renderGrid.Output = try await APIHandler(provider: provider).renderGrid(
            .init(query: .init(cell: 0))
        )
        guard case .badRequest = output else {
            XCTFail("expected a 400 reply")
            throw UnexpectedShape.output
        }
        XCTAssertEqual(provider.renderGridCalls, [])
    }

    internal func testTheClockRouteReadsTheClockCapturesAreStampedWith() async throws {
        let before: Int64 = RunnerClock.nowMs()
        let output: Operations.clock.Output = try await APIHandler(provider: FakeElementProvider()).clock(.init())
        guard case .ok(let success) = output, case .json(let body) = success.body else {
            XCTFail("expected a 200 reply")
            throw UnexpectedShape.output
        }
        XCTAssertGreaterThanOrEqual(body.ms, before)
        XCTAssertLessThanOrEqual(body.ms, RunnerClock.nowMs())
    }

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}

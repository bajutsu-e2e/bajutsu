import Foundation

/// One screen capture reduced to a luminance byte per cell (BE-0547).
public struct RenderGridCapture {
    /// Cells per row.
    public let columns: Int
    /// Rows of cells.
    public let rows: Int
    /// Mean luminance of each cell, in row order.
    public let luma: Data
    /// `RunnerClock.nowMs()` read just before the capture, so a grid never claims to be newer than
    /// its pixels.
    public let capturedAt: Int64

    /// Creates a capture from an already-reduced grid.
    public init(columns: Int, rows: Int, luma: Data, capturedAt: Int64) {
        self.columns = columns
        self.rows = rows
        self.luma = luma
        self.capturedAt = capturedAt
    }
}

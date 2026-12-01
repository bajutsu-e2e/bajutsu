import Foundation

/// One screen capture reduced to a luminance byte per cell (BE-0547).
public struct RenderGridCapture {
    public let columns: Int
    public let rows: Int
    /// Mean luminance of each cell, in row order.
    public let luma: Data
    /// `RunnerClock.nowMs()` read just before the capture, so a grid never claims to be newer than
    /// its pixels.
    public let capturedAt: Int64

    public init(columns: Int, rows: Int, luma: Data, capturedAt: Int64) {
        self.columns = columns
        self.rows = rows
        self.luma = luma
        self.capturedAt = capturedAt
    }
}

/// The monotonic clock the host marks an actuation on and captures are stamped with.
public enum RunnerClock {
    public static func nowMs() -> Int64 {
        Int64(ProcessInfo.processInfo.systemUptime * 1000)
    }
}

/// Reduces RGBA pixels to a luminance grid. The weights are Rec. 601's in 8-bit fixed point, the
/// same arithmetic the Android resident server uses.
public enum LumaGrid {
    /// - Parameters:
    ///   - pixels: Four bytes per pixel in R, G, B, X order, `bytesPerRow` apart row to row.
    ///   - cell: The edge of one cell in pixels. A cell at the right or bottom edge averages only the
    ///     pixels that exist.
    public static func compute(
        pixels: [UInt8], width: Int, height: Int, bytesPerRow: Int, cell: Int
    ) -> (columns: Int, rows: Int, luma: Data) {
        let columns = (width + cell - 1) / cell
        let rows = (height + cell - 1) / cell
        var luma = Data(count: columns * rows)
        var sums = [Int](repeating: 0, count: columns)
        pixels.withUnsafeBufferPointer { buffer in
            for row in 0..<rows {
                let top = row * cell
                let bandHeight = min(cell, height - top)
                for column in 0..<columns { sums[column] = 0 }
                for y in top..<(top + bandHeight) {
                    var offset = y * bytesPerRow
                    var left = 0
                    for column in 0..<columns {
                        let right = min(left + cell, width)
                        var sum = 0
                        for _ in left..<right {
                            sum += (77 * Int(buffer[offset]) + 150 * Int(buffer[offset + 1])
                                + 29 * Int(buffer[offset + 2])) >> 8
                            offset += 4
                        }
                        sums[column] += sum
                        left = right
                    }
                }
                for column in 0..<columns {
                    let area = min(cell, width - column * cell) * bandHeight
                    luma[row * columns + column] = UInt8(sums[column] / area)
                }
            }
        }
        return (columns, rows, luma)
    }
}

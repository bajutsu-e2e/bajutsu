import Accelerate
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
        Int64(ProcessInfo.processInfo.systemUptime * 1_000)
    }
}

/// Reduces RGBA pixels to a luminance grid with Rec. 601's weights in 8-bit fixed point, as the
/// Android resident server does.
///
/// The per-pixel work goes through Accelerate: the runner ships as a Debug build, where a Swift loop
/// over a full screen of pixels took about a second per capture.
public enum LumaGrid {
    /// - Parameters:
    ///   - pixels: Four bytes per pixel in R, G, B, X order, `bytesPerRow` apart row to row.
    ///   - cell: The edge of one cell in pixels. A cell at the right or bottom edge averages only the
    ///     pixels that exist.
    /// - Returns: nil when the luminance conversion fails.
    public static func compute(
        pixels: [UInt8],
        width: Int,
        height: Int,
        bytesPerRow: Int,
        cell: Int
    ) -> (columns: Int, rows: Int, luma: Data)? {
        let columns: Int = (width + cell - 1) / cell
        let rows: Int = (height + cell - 1) / cell
        var plane = [UInt8](repeating: 0, count: width * height)
        guard convert(pixels, into: &plane, width: width, height: height, bytesPerRow: bytesPerRow)
        else { return nil }
        var luma = Data(count: columns * rows)
        // One band of cell rows summed down each pixel column, then across each cell.
        var band = [Float](repeating: 0, count: width)
        var line = [Float](repeating: 0, count: width)
        plane.withUnsafeBufferPointer { planeBuffer in
            band.withUnsafeMutableBufferPointer { bandBuffer in
                line.withUnsafeMutableBufferPointer { lineBuffer in
                    for row in 0..<rows {
                        let top: Int = row * cell
                        let bandHeight: Int = min(cell, height - top)
                        vDSP_vclr(bandBuffer.baseAddress!, 1, vDSP_Length(width))
                        for y in top..<(top + bandHeight) {
                            vDSP_vfltu8(
                                planeBuffer.baseAddress! + y * width,
                                1,
                                lineBuffer.baseAddress!,
                                1,
                                vDSP_Length(width)
                            )
                            vDSP_vadd(
                                lineBuffer.baseAddress!,
                                1,
                                bandBuffer.baseAddress!,
                                1,
                                bandBuffer.baseAddress!,
                                1,
                                vDSP_Length(width)
                            )
                        }
                        for column in 0..<columns {
                            let left: Int = column * cell
                            let span: Int = min(cell, width - left)
                            var sum: Float = 0
                            vDSP_sve(bandBuffer.baseAddress! + left, 1, &sum, vDSP_Length(span))
                            luma[row * columns + column] = UInt8(Int(sum) / (span * bandHeight))
                        }
                    }
                }
            }
        }
        return (columns, rows, luma)
    }

    private static func convert(
        _ pixels: [UInt8],
        into plane: inout [UInt8],
        width: Int,
        height: Int,
        bytesPerRow: Int
    ) -> Bool {
        pixels.withUnsafeBytes { source in
            plane.withUnsafeMutableBytes { destination in
                var input = vImage_Buffer(
                    data: UnsafeMutableRawPointer(mutating: source.baseAddress!),
                    height: vImagePixelCount(height),
                    width: vImagePixelCount(width),
                    rowBytes: bytesPerRow
                )
                var output = vImage_Buffer(
                    data: destination.baseAddress!,
                    height: vImagePixelCount(height),
                    width: vImagePixelCount(width),
                    rowBytes: width
                )
                let weights: [Int16] = [77, 150, 29, 0]
                return vImageMatrixMultiply_ARGB8888ToPlanar8(
                    &input,
                    &output,
                    weights,
                    256,
                    nil,
                    0,
                    vImage_Flags(kvImageNoFlags)
                )
                    == kvImageNoError
            }
        }
    }
}

import Accelerate
import Foundation

/// Reduces RGBA pixels to a luminance grid with Rec. 601's weights in 8-bit fixed point, as the
/// Android resident server does.
///
/// The per-pixel work goes through Accelerate: the runner ships as a Debug build, where a Swift loop
/// over a full screen of pixels took about a second per capture.
public enum LumaGrid {
    /// The Rec. 601 weights in 8-bit fixed point, in R, G, B, X order.
    private static let redWeight: Int16 = 77
    private static let greenWeight: Int16 = 150
    private static let blueWeight: Int16 = 29
    private static let weights: [Int16] = [redWeight, greenWeight, blueWeight, 0]
    private static let weightDivisor: Int32 = 256

    // The tuple is this public method's return type, so it cannot become a struct.
    /// Reduces the pixels to one mean luminance byte per cell.
    ///
    /// - Parameters:
    ///   - pixels: Four bytes per pixel in R, G, B, X order, `bytesPerRow` apart row to row.
    ///   - width: The image's width in pixels.
    ///   - height: The image's height in pixels.
    ///   - bytesPerRow: The stride of one row of `pixels`.
    ///   - cell: The edge of one cell in pixels. A cell at the right or bottom edge averages only the
    ///     pixels that exist.
    /// - Returns: nil when the luminance conversion fails.
    public static func compute(
        pixels: [UInt8],
        width: Int,
        height: Int,
        bytesPerRow: Int,
        cell: Int
    ) -> (columns: Int, rows: Int, luma: Data)? {  // swiftlint:disable:this large_tuple
        let columns: Int = (width + cell - 1) / cell
        let rows: Int = (height + cell - 1) / cell
        var plane = [UInt8](repeating: 0, count: width * height)
        guard convert(pixels, into: &plane, width: width, height: height, bytesPerRow: bytesPerRow)
        else {
            return nil
        }
        return (columns, rows, average(plane, width: width, height: height, cell: cell))
    }

    private static func average(_ plane: [UInt8], width: Int, height: Int, cell: Int) -> Data {
        let columns: Int = (width + cell - 1) / cell
        let rows: Int = (height + cell - 1) / cell
        var luma = Data(count: columns * rows)
        // One band of cell rows summed down each pixel column, then across each cell.
        var band = [Float](repeating: 0, count: width)
        var line = [Float](repeating: 0, count: width)
        plane.withUnsafeBufferPointer { planeBuffer in
            band.withUnsafeMutableBufferPointer { bandBuffer in
                line.withUnsafeMutableBufferPointer { lineBuffer in
                    guard let planeBase = planeBuffer.baseAddress, let bandBase = bandBuffer.baseAddress,
                        let lineBase = lineBuffer.baseAddress
                    else {
                        preconditionFailure("a screen capture has at least one pixel")
                    }
                    for row in 0..<rows {
                        let top: Int = row * cell
                        let bandHeight: Int = min(cell, height - top)
                        vDSP_vclr(bandBase, 1, vDSP_Length(width))
                        for pixelRow in top..<(top + bandHeight) {
                            vDSP_vfltu8(planeBase + pixelRow * width, 1, lineBase, 1, vDSP_Length(width))
                            vDSP_vadd(lineBase, 1, bandBase, 1, bandBase, 1, vDSP_Length(width))
                        }
                        for column in 0..<columns {
                            let left: Int = column * cell
                            let span: Int = min(cell, width - left)
                            var sum: Float = 0
                            vDSP_sve(bandBase + left, 1, &sum, vDSP_Length(span))
                            luma[row * columns + column] = UInt8(Int(sum) / (span * bandHeight))
                        }
                    }
                }
            }
        }
        return luma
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
                guard let sourceBase = source.baseAddress, let destinationBase = destination.baseAddress
                else {
                    preconditionFailure("a screen capture has at least one pixel")
                }
                var input = vImage_Buffer(
                    data: UnsafeMutableRawPointer(mutating: sourceBase),
                    height: vImagePixelCount(height),
                    width: vImagePixelCount(width),
                    rowBytes: bytesPerRow
                )
                var output = vImage_Buffer(
                    data: destinationBase,
                    height: vImagePixelCount(height),
                    width: vImagePixelCount(width),
                    rowBytes: width
                )
                return vImageMatrixMultiply_ARGB8888ToPlanar8(
                    &input,
                    &output,
                    weights,
                    weightDivisor,
                    nil,
                    0,
                    vImage_Flags(kvImageNoFlags)
                )
                    == kvImageNoError
            }
        }
    }
}

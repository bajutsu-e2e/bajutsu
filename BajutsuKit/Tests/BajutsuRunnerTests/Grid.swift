import Foundation

/// A computed luminance grid, named so a test need not spell the tuple.
internal struct Grid {
    internal let columns: Int
    internal let rows: Int
    internal let luma: Data
}

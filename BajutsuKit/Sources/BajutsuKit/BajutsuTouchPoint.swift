/// A contact point in the window's coordinate space, in points.
public struct BajutsuTouchPoint: Equatable {
    // Public API: the name cannot grow to the minimum identifier length.
    /// The horizontal coordinate, in points.
    public var x: Double  // swiftlint:disable:this identifier_name
    // Public API: the name cannot grow to the minimum identifier length.
    /// The vertical coordinate, in points.
    public var y: Double  // swiftlint:disable:this identifier_name

    /// Creates a point from its two coordinates.
    public init(x horizontal: Double, y vertical: Double) {
        self.x = horizontal
        self.y = vertical
    }

    internal func distance(to other: Self) -> Double {
        ((self.x - other.x) * (self.x - other.x) + (self.y - other.y) * (self.y - other.y)).squareRoot()
    }
}

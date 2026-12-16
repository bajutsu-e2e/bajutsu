import Foundation

// The tuple is the public type of every `frame` property, so it cannot become a struct.
/// An element's frame in screen points.
public typealias ElementFrame = (x: Double, y: Double, width: Double, height: Double)
// swiftlint:disable:previous large_tuple

/// A single element snapshot returned by the provider.
public struct ElementSnapshot {
    /// The accessibility identifier, nil when the element has none.
    public let identifier: String?
    /// The accessibility label.
    public let label: String?
    /// The accessibility value.
    public let value: String?
    /// The normalized trait names.
    public let traits: [String]
    /// The frame in screen points.
    public let frame: ElementFrame
    /// Opaque reference the provider uses to act on this element later.
    public let backingElement: AnyObject

    /// Creates a snapshot from already-normalized attributes.
    public init(
        identifier: String?,
        label: String?,
        value: String?,
        traits: [String],
        frame: ElementFrame,
        backingElement: AnyObject
    ) {
        self.identifier = identifier
        self.label = label
        self.value = value
        self.traits = traits
        self.frame = frame
        self.backingElement = backingElement
    }
}

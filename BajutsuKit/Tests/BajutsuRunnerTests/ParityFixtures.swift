import Foundation

@testable import BajutsuRunner

/// The elements both implementations are driven with.
internal enum ParityFixtures {
    internal enum ShapeError: Error { case shape }

    private static let originX: Double = 10
    private static let originY: Double = 20
    private static let width: Double = 100
    private static let height: Double = 44

    internal static let sample = ElementSnapshot(
        identifier: "home.title",
        label: "Home",
        value: "v",
        traits: ["staticText"],
        frame: (originX, originY, width, height),
        backingElement: NSObject()
    )
    internal static let bare = ElementSnapshot(
        identifier: nil,
        label: nil,
        value: nil,
        traits: [],
        frame: (0, 0, 1, 1),
        backingElement: NSObject()
    )
}

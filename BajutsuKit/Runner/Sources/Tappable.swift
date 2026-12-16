import XCTest

/// The tap operations `XCUIElement` and `XCUICoordinate` already share, so `tap` picks its target
/// once — the element itself, or the point its frame yields for a browser element (BE-0396) — and
/// keeps one copy of the taps / duration branch rather than one per target kind.
internal protocol Tappable {
    func tap()
    func doubleTap()
    func press(forDuration duration: TimeInterval)
}

extension XCUIElement: Tappable {}
extension XCUICoordinate: Tappable {}

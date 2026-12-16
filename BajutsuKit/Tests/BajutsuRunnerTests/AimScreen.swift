@testable import BajutsuRunner

/// What the fake XCUITest queries answer for one `HandleTapAim.decide` call.
internal struct AimScreen {
    internal var centerInApp: Bool = true
    internal var hittable: Bool = true
    internal var exists: Bool = true
    /// The element's own frame; nil accepts any point.
    internal var frame: ElementFrame?
}
